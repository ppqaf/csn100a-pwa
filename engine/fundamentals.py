"""CSN100A Stock Safety Audit Engine ("2.查股排雷" + Dividend/30Y Bond Spread + Business Logic).

Faithfully ports the exact rules from ppqaf/investment-rules-dashboard:
- 6 Fundamental Factors (weights: 20, 20, 18, 14, 14, 14 = 100)
- 4 Financial Fraud Red Flags (any 1 triggered -> immediate veto score 0/100)
- Dynamic stock-specific WACC (live CN 10Y yield + 60d annualized volatility Blume-shrunk beta + leverage)
- Real TTM Dividend Yield, Latest Annual Payout Ratio (分红率), and Spread vs Live 30Y China Gov Bond Yield
- Core Supply/Demand & Business Logic profiles for all 100 constituents.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import json
import logging
import math
from pathlib import Path
import random
import sqlite3
import time
from typing import Any

import requests

from .config import CONFIG_DIR, HTTP_HEADERS

logger = logging.getLogger(__name__)

BUSINESS_LOGIC_FILE = CONFIG_DIR / "business_logic.json"

EM_F10_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
EM_WEB_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"

# Default fallback yields only if Eastmoney Treasury API is unreachable
DEFAULT_CN10Y = 1.54
DEFAULT_CN30Y = 1.95
CACHE_TTL_DAYS = 7


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HTTP_HEADERS)
    s.headers["Referer"] = "https://emweb.securities.eastmoney.com/"
    return s


def _num(v: Any) -> float | None:
    if v is None or v == "" or v == "-":
        return None
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _fmt_amt(v: float | None) -> str:
    if v is None:
        return "--"
    av = abs(v)
    sign = "-" if v < 0 else ""
    if av >= 1e8:
        return f"{sign}{av / 1e8:.2f}亿元"
    if av >= 1e4:
        return f"{sign}{av / 1e4:.1f}万元"
    return f"{sign}{av:.0f}元"


def _fmt_pct_sign(v: float | None) -> str:
    if v is None:
        return "--"
    return f"{'+' if v >= 0 else ''}{v:.1f}%"


def _calc_yoy(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or abs(prev) < 1e-6:
        return None
    return ((cur - prev) / abs(prev)) * 100.0


def _secucode(code: str) -> str:
    sfx = "SH" if code.startswith(("6", "9")) else ("BJ" if code.startswith(("8", "4")) else "SZ")
    return f"{code}.{sfx}"


def build_f10_url(code: str) -> str:
    pfx = "SH" if code.startswith(("6", "9")) else ("BJ" if code.startswith(("8", "4")) else "SZ")
    return f"https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?type=web&code={pfx}{code}#/cwfx"


def load_business_logic(path: Path | str = BUSINESS_LOGIC_FILE) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def resolve_business_logic(
    constituent: dict[str, Any],
    profiles: dict[str, Any],
) -> dict[str, str]:
    code = constituent["code"]
    overrides = profiles.get("stock_overrides", {})
    if code in overrides:
        return dict(overrides[code])
    sub = constituent.get("sub_segment", "")
    sub_map = profiles.get("sub_segments", {})
    if sub in sub_map:
        return dict(sub_map[sub])
    return {
        "demand": f"聚焦{constituent.get('sector_name', '基础设施')}领域的{sub or '核心环节'}建设与更新升级需求。",
        "supply": "具备细分环节资质认证、项目履约经验与规模化交付壁垒。",
        "model": "以主营业务订单与持续现金回款为核心，关注毛利率与应收周转。",
    }


def fetch_china_bond_yields(timeout: float = 12.0) -> dict[str, Any]:
    """Fetch live China 10Y (EMM00166466) and 30Y (EMM00166469) Government Bond yields."""
    s = _session()
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            r = s.get(
                EM_WEB_URL,
                params={
                    "reportName": "RPTA_WEB_TREASURYYIELD",
                    "columns": "SOLAR_DATE,EMM00166466,EMM00166469",
                    "pageSize": "5",
                    "sortColumns": "SOLAR_DATE",
                    "sortTypes": "-1",
                },
                timeout=timeout,
            )
            r.raise_for_status()
            rows = (r.json().get("result") or {}).get("data") or []
            for row in rows:
                y10 = _num(row.get("EMM00166466"))
                y30 = _num(row.get("EMM00166469"))
                if y10 is not None and y30 is not None:
                    dt = str(row.get("SOLAR_DATE", ""))[:10]
                    return {
                        "cn10y": round(y10, 4),
                        "cn30y": round(y30, 4),
                        "date": dt,
                        "source": "中债收益率曲线",
                    }
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.8 * (attempt + 1))
    logger.warning("Failed to fetch live China bond yields (%s); using fallback", last_exc)
    return {
        "cn10y": DEFAULT_CN10Y,
        "cn30y": DEFAULT_CN30Y,
        "date": "",
        "source": "参考基准",
    }


def _fetch_em_report(
    session: requests.Session,
    url: str,
    report_name: str,
    flt: str,
    page_size: int = 8,
    extra_params: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> list[dict[str, Any]]:
    params: dict[str, str] = {
        "reportName": report_name,
        "columns": "ALL",
        "filter": flt,
        "pageSize": str(page_size),
        "sortColumns": "REPORT_DATE",
        "sortTypes": "-1",
    }
    if extra_params:
        params.update(extra_params)
    for attempt in range(2):
        try:
            r = session.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return (r.json().get("result") or {}).get("data") or []
        except Exception:
            if attempt == 1:
                return []
            time.sleep(0.25 + random.uniform(0.05, 0.15))
    return []


def _find_same_season_prior(rows: list[dict[str, Any]], cur: dict[str, Any] | None) -> dict[str, Any] | None:
    if not cur or not rows:
        return None
    cur_dt = str(cur.get("REPORT_DATE", ""))[:10]
    if len(cur_dt) < 10:
        return None
    try:
        target_year = int(cur_dt[:4]) - 1
        target_md = cur_dt[5:10]
        target = f"{target_year}-{target_md}"
        for r in rows[1:]:
            if str(r.get("REPORT_DATE", ""))[:10] == target:
                return r
    except ValueError:
        return None
    return None


def _format_report_label(row: dict[str, Any] | None) -> str:
    if not row:
        return "最新财报"
    dt = str(row.get("REPORT_DATE", ""))[:10]
    if len(dt) < 7:
        return "最新财报"
    y, m = dt[:4], dt[5:7]
    if m == "03":
        return f"{y}一季报"
    if m == "06":
        return f"{y}中报"
    if m == "09":
        return f"{y}三季报"
    if m == "12":
        return f"{y}年报"
    return dt


def fetch_stock_f10_bundle(code: str) -> dict[str, Any]:
    """Fetch A-share F10 main indicators, balance/income/cashflow statements, and dividend history."""
    s = _session()
    sc = _secucode(code)
    flt_secu = f'(SECUCODE="{sc}")'
    flt_code = f'(SECURITY_CODE="{code}")'
    hsf10 = {"source": "HSF10", "client": "PC"}

    main_rows = _fetch_em_report(s, EM_F10_URL, "RPT_F10_FINANCE_MAINFINADATA", flt_secu, 8, hsf10)
    bal_rows = _fetch_em_report(s, EM_F10_URL, "RPT_F10_FINANCE_GBALANCE", flt_secu, 8, hsf10)
    inc_rows = _fetch_em_report(s, EM_F10_URL, "RPT_F10_FINANCE_GINCOME", flt_secu, 8, hsf10)
    cf_rows = _fetch_em_report(s, EM_F10_URL, "RPT_F10_FINANCE_GCASHFLOW", flt_secu, 8, hsf10)
    div_rows = _fetch_em_report(s, EM_WEB_URL, "RPT_SHAREBONUS_DET", flt_code, 8)
    rel_rows = _fetch_em_report(
        s, EM_F10_URL, "RPT_F10_EH_RELATION", flt_secu, 6, {**hsf10, "sortColumns": "END_DATE"}
    )

    actual_controller: str | None = None
    controlling_shareholder: str | None = None
    controller_ratio: float | None = None
    for rr in rel_rows:
        rel_type = str(rr.get("RELATED_RELATION") or "").strip()
        h_name = str(rr.get("HOLDER_NAME") or "").strip()
        if not h_name:
            continue
        if rel_type == "实际控制人" and actual_controller is None:
            actual_controller = h_name
            controller_ratio = _num(rr.get("HOLD_RATIO"))
        elif rel_type == "控股股东" and controlling_shareholder is None:
            controlling_shareholder = h_name
            if controller_ratio is None:
                controller_ratio = _num(rr.get("HOLD_RATIO"))

    is_full_f10 = len(bal_rows) > 0
    if not bal_rows:
        bal_rows = _fetch_em_report(s, EM_WEB_URL, "RPT_DMSK_FN_BALANCE", flt_code, 8)
    if not inc_rows:
        inc_rows = _fetch_em_report(s, EM_WEB_URL, "RPT_DMSK_FN_INCOME", flt_code, 8)
    if not cf_rows:
        cf_rows = _fetch_em_report(s, EM_WEB_URL, "RPT_DMSK_FN_CASHFLOW", flt_code, 8)

    if not main_rows and not bal_rows and not inc_rows and not cf_rows:
        return {"ok": False, "code": code}

    m0 = main_rows[0] if main_rows else None
    b0 = bal_rows[0] if bal_rows else None
    b_yoy = _find_same_season_prior(bal_rows, b0)
    i0 = inc_rows[0] if inc_rows else None
    i_yoy = _find_same_season_prior(inc_rows, i0)
    c0 = cf_rows[0] if cf_rows else None

    total_assets = _num(b0.get("TOTAL_ASSETS")) if b0 else None
    total_liab = _num(b0.get("TOTAL_LIABILITIES")) if b0 else None
    total_equity = _num(b0.get("TOTAL_EQUITY")) if b0 else None
    parent_equity = (_num(b0.get("TOTAL_PARENT_EQUITY")) if b0 else None) or total_equity
    debt_ratio = (
        (_num(m0.get("ZCFZL")) if m0 else None)
        or (_num(b0.get("DEBT_ASSET_RATIO")) if b0 else None)
        or ((total_liab / total_assets * 100.0) if (total_assets and total_liab is not None) else None)
    )

    monetary_funds = _num(b0.get("MONETARYFUNDS")) if b0 else None
    trade_fin = (
        (_num(b0.get("TRADE_FINASSET_NOTFVTPL")) if b0 else None)
        or (_num(b0.get("TRADE_FINASSET")) if b0 else None)
        or 0.0
    )
    cash = (monetary_funds + max(0.0, trade_fin)) if monetary_funds is not None else None

    debt_fields = [
        "SHORT_LOAN",
        "NONCURRENT_LIAB_1YEAR",
        "LONG_LOAN",
        "BOND_PAYABLE",
        "SHORT_BOND_PAYABLE",
        "LEASE_LIAB",
    ]
    short_debt_fields = ["SHORT_LOAN", "NONCURRENT_LIAB_1YEAR", "SHORT_BOND_PAYABLE"]
    interest_debt = 0.0
    short_debt = 0.0
    any_debt_field = False
    if b0:
        for k in debt_fields:
            if k in b0:
                any_debt_field = True
            val = _num(b0.get(k))
            if val is not None and val > 0:
                interest_debt += val
                if k in short_debt_fields:
                    short_debt += val
    has_debt_detail = is_full_f10 or any_debt_field

    has_goodwill = bool(b0 and ("GOODWILL" in b0 or is_full_f10))
    goodwill = _num(b0.get("GOODWILL")) if b0 else None
    if is_full_f10 and goodwill is None:
        goodwill = 0.0

    receivables = (_num(b0.get("ACCOUNTS_RECE")) if b0 else None) or (_num(b0.get("NOTE_ACCOUNTS_RECE")) if b0 else None)
    prev_rece = (_num(b_yoy.get("ACCOUNTS_RECE")) if b_yoy else None) or (_num(b_yoy.get("NOTE_ACCOUNTS_RECE")) if b_yoy else None)
    receivables_yoy = (
        (_num(b0.get("ACCOUNTS_RECE_YOY")) if b0 else None)
        or (_num(b0.get("NOTE_ACCOUNTS_RECE_YOY")) if b0 else None)
        or _calc_yoy(receivables, prev_rece)
    )

    inventory = _num(b0.get("INVENTORY")) if b0 else None
    prev_inv = _num(b_yoy.get("INVENTORY")) if b_yoy else None
    inventory_yoy = (_num(b0.get("INVENTORY_YOY")) if b0 else None) or _calc_yoy(inventory, prev_inv)

    other_rece = (_num(b0.get("TOTAL_OTHER_RECE")) if b0 else None) or (_num(b0.get("OTHER_RECE")) if b0 else None)
    prev_other_rece = (_num(b_yoy.get("TOTAL_OTHER_RECE")) if b_yoy else None) or (_num(b_yoy.get("OTHER_RECE")) if b_yoy else None)
    other_rece_yoy = (
        (_num(b0.get("TOTAL_OTHER_RECE_YOY")) if b0 else None)
        or (_num(b0.get("OTHER_RECE_YOY")) if b0 else None)
        or _calc_yoy(other_rece, prev_other_rece)
    )

    prepayment = _num(b0.get("PREPAYMENT")) if b0 else None
    prev_prepay = _num(b_yoy.get("PREPAYMENT")) if b_yoy else None
    prepayment_yoy = (_num(b0.get("PREPAYMENT_YOY")) if b0 else None) or _calc_yoy(prepayment, prev_prepay)

    cip = _num(b0.get("CIP")) if b0 else None
    if cip is None and is_full_f10:
        cip = 0.0
    prev_cip = _num(b_yoy.get("CIP")) if b_yoy else None
    fixed_asset = _num(b0.get("FIXED_ASSET")) if b0 else None

    revenue = (
        (_num(i0.get("TOTAL_OPERATE_INCOME")) if i0 else None)
        or (_num(i0.get("OPERATE_INCOME")) if i0 else None)
        or (_num(m0.get("TOTALOPERATEREVE")) if m0 else None)
    )
    prev_rev = (
        (_num(i_yoy.get("TOTAL_OPERATE_INCOME")) if i_yoy else None)
        or (_num(i_yoy.get("OPERATE_INCOME")) if i_yoy else None)
    )
    revenue_yoy = (
        (_num(m0.get("TOTALOPERATEREVETZ")) if m0 else None)
        or (_num(i0.get("TOTAL_OPERATE_INCOME_YOY")) if i0 else None)
        or (_num(i0.get("TOI_RATIO")) if i0 else None)
        or _calc_yoy(revenue, prev_rev)
    )

    sale_exp = _num(i0.get("SALE_EXPENSE")) if i0 else None
    manage_exp = _num(i0.get("MANAGE_EXPENSE")) if i0 else None
    research_exp = _num(i0.get("RESEARCH_EXPENSE")) if i0 else None
    prev_sale = _num(i_yoy.get("SALE_EXPENSE")) if i_yoy else None
    prev_manage = _num(i_yoy.get("MANAGE_EXPENSE")) if i_yoy else None
    prev_research = _num(i_yoy.get("RESEARCH_EXPENSE")) if i_yoy else None

    has_opex = bool(revenue and revenue > 0 and (sale_exp is not None or manage_exp is not None))
    opex_ratio = (
        (((sale_exp or 0.0) + (manage_exp or 0.0) + (research_exp or 0.0)) / revenue * 100.0)
        if has_opex and revenue
        else None
    )
    sga_ratio = (
        (((sale_exp or 0.0) + (manage_exp or 0.0)) / revenue * 100.0)
        if has_opex and revenue
        else None
    )
    rd_ratio = ((research_exp / revenue * 100.0) if (revenue and revenue > 0 and research_exp is not None) else None)

    has_prev_opex = bool(prev_rev and prev_rev > 0 and (prev_sale is not None or prev_manage is not None))
    prev_opex_ratio = (
        (((prev_sale or 0.0) + (prev_manage or 0.0) + (prev_research or 0.0)) / prev_rev * 100.0)
        if has_prev_opex and prev_rev
        else None
    )
    prev_sga_ratio = (
        (((prev_sale or 0.0) + (prev_manage or 0.0)) / prev_rev * 100.0)
        if has_prev_opex and prev_rev
        else None
    )

    # Gross margin & YoY comparison from MAINFINADATA
    m_yoy = _find_same_season_prior(main_rows, m0)
    gross_margin = _num(m0.get("XSMLL")) if m0 else None
    prev_gross_margin = _num(m_yoy.get("XSMLL")) if m_yoy else None
    net_margin = _num(m0.get("XSJLL")) if m0 else None

    # Asset & credit impairment losses (Eastmoney reports losses as negative in newer accounting standards)
    asset_imp = _num(i0.get("ASSET_IMPAIRMENT_LOSS")) if i0 else None
    if asset_imp is None and i0:
        asset_imp = _num(i0.get("ASSET_IMPAIRMENT_INCOME"))
    credit_imp = _num(i0.get("CREDIT_IMPAIRMENT_LOSS")) if i0 else None
    if credit_imp is None and i0:
        credit_imp = _num(i0.get("CREDIT_IMPAIRMENT_INCOME"))
    impairment_loss: float | None = None
    if asset_imp is not None or credit_imp is not None:
        # Sum net impairment hit (positive magnitude = loss reducing profit)
        raw_imp = 0.0
        for v in (asset_imp, credit_imp):
            if v is not None:
                raw_imp += -v if v < 0 else v
        impairment_loss = raw_imp

    interest_expense = _num(i0.get("FE_INTEREST_EXPENSE")) if i0 else None
    interest_income = _num(i0.get("FE_INTEREST_INCOME")) if i0 else None
    net_profit = (_num(m0.get("PARENTNETPROFIT")) if m0 else None) or (_num(i0.get("PARENT_NETPROFIT")) if i0 else None)
    prev_net_profit = (
        (_num(m_yoy.get("PARENTNETPROFIT")) if m_yoy else None)
        or (_num(i_yoy.get("PARENT_NETPROFIT")) if i_yoy else None)
    )
    net_profit_yoy = (
        (_num(m0.get("PARENTNETPROFITTZ")) if m0 else None)
        or (_num(i0.get("PARENT_NETPROFIT_YOY")) if i0 else None)
        or _calc_yoy(net_profit, prev_net_profit)
    )
    deduct_profit = (_num(m0.get("KCFJCXSYJLR")) if m0 else None) or (_num(i0.get("DEDUCT_PARENT_NETPROFIT")) if i0 else None)
    prev_deduct_profit = (
        (_num(m_yoy.get("KCFJCXSYJLR")) if m_yoy else None)
        or (_num(i_yoy.get("DEDUCT_PARENT_NETPROFIT")) if i_yoy else None)
    )
    deduct_profit_yoy = (
        (_num(m0.get("KCFJCXSYJLRTZ")) if m0 else None)
        or (_num(i0.get("DEDUCT_PARENT_NETPROFIT_YOY")) if i0 else None)
        or _calc_yoy(deduct_profit, prev_deduct_profit)
    )

    ocf = _num(c0.get("NETCASH_OPERATE")) if c0 else None
    capex_raw = _num(c0.get("CONSTRUCT_LONG_ASSET")) if c0 else None
    capex = abs(capex_raw) if capex_raw is not None else None
    fcf = (ocf - capex) if (ocf is not None and capex is not None) else None

    roic = _num(m0.get("ROIC")) if m0 else None
    roe = _num(m0.get("ROEJQ")) if m0 else None
    bvps = _num(m0.get("BPS")) if m0 else None

    # Multi-year completed annual reports (YYYY-12-31) for prior-year loss / big-bath / payout checks
    annual_profit_by_year: dict[str, float] = {}
    annual_deduct_by_year: dict[str, float] = {}
    annual_eps_by_year: dict[str, float] = {}
    annual_rev_by_year: dict[str, float] = {}
    for mr in main_rows:
        rdt = str(mr.get("REPORT_DATE", ""))[:10]
        if rdt.endswith("-12-31"):
            yr = rdt[:4]
            p_val = _num(mr.get("PARENTNETPROFIT"))
            d_val = _num(mr.get("KCFJCXSYJLR"))
            eps_val = _num(mr.get("EPSJB"))
            rev_val = _num(mr.get("TOTALOPERATEREVE"))
            if p_val is not None:
                annual_profit_by_year[yr] = p_val
            if d_val is not None:
                annual_deduct_by_year[yr] = d_val
            if eps_val is not None:
                annual_eps_by_year[yr] = eps_val
            if rev_val is not None:
                annual_rev_by_year[yr] = rev_val

    sorted_annual_years = sorted(annual_profit_by_year.keys(), reverse=True)
    annual_history = [
        {
            "year": yr,
            "net_profit": annual_profit_by_year.get(yr),
            "deduct_profit": annual_deduct_by_year.get(yr),
            "revenue": annual_rev_by_year.get(yr),
        }
        for yr in sorted_annual_years[:3]
    ]

    # Dividend aggregation: TTM cash dividend per share & Latest Completed Fiscal Year Payout Ratio
    now_dt = datetime.now(timezone.utc).date()
    cutoff_365 = (now_dt - timedelta(days=365)).strftime("%Y-%m-%d")
    ttm_dps = 0.0
    div_by_fiscal_year: dict[str, float] = {}
    total_cash_by_fiscal_year: dict[str, float] = {}

    for dr in div_rows:
        progress = str(dr.get("ASSIGN_PROGRESS", ""))
        if "不分配" in progress:
            continue
        pretax_10 = _num(dr.get("PRETAX_BONUS_RMB"))
        if pretax_10 is None or pretax_10 <= 0:
            continue
        dps = pretax_10 / 10.0
        ex_dt = str(dr.get("EX_DIVIDEND_DATE") or dr.get("EQUITY_RECORD_DATE") or "")[:10]
        rep_dt = str(dr.get("REPORT_DATE") or "")[:10]
        shares = _num(dr.get("TOTAL_SHARES"))

        if ex_dt and ex_dt >= cutoff_365 and ("实施" in progress or ex_dt <= now_dt.strftime("%Y-%m-%d")):
            ttm_dps += dps

        if len(rep_dt) >= 4:
            fy = rep_dt[:4]
            div_by_fiscal_year[fy] = div_by_fiscal_year.get(fy, 0.0) + dps
            if shares and shares > 0:
                total_cash_by_fiscal_year[fy] = total_cash_by_fiscal_year.get(fy, 0.0) + dps * shares

    payout_ratio: float | None = None
    payout_year: str | None = None
    for yr in sorted_annual_years:
        prof = annual_profit_by_year[yr]
        if prof <= 0:
            continue
        if yr in total_cash_by_fiscal_year and total_cash_by_fiscal_year[yr] > 0:
            payout_ratio = round(min(200.0, (total_cash_by_fiscal_year[yr] / prof) * 100.0), 1)
            payout_year = yr
            break
        if yr in div_by_fiscal_year and yr in annual_eps_by_year and annual_eps_by_year[yr] > 0:
            payout_ratio = round(min(200.0, (div_by_fiscal_year[yr] / annual_eps_by_year[yr]) * 100.0), 1)
            payout_year = yr
            break
    # If latest completed annual year had zero dividend explicitly
    if payout_ratio is None and sorted_annual_years:
        latest_yr = sorted_annual_years[0]
        if annual_profit_by_year[latest_yr] > 0:
            payout_ratio = 0.0
            payout_year = latest_yr

    return {
        "ok": True,
        "schema_version": 3,
        "code": code,
        "source": "东财F10三大报表" if is_full_f10 else "东财财报中心",
        "report_label": _format_report_label(m0 or b0 or i0 or c0),
        "actual_controller": actual_controller,
        "controlling_shareholder": controlling_shareholder,
        "controller_ratio": controller_ratio,
        "total_assets": total_assets,
        "total_liab": total_liab,
        "parent_equity": parent_equity,
        "debt_ratio": debt_ratio,
        "monetary_funds": monetary_funds,
        "cash": cash,
        "interest_debt": interest_debt,
        "short_debt": short_debt,
        "has_debt_detail": has_debt_detail,
        "goodwill": goodwill,
        "has_goodwill": has_goodwill,
        "has_full_balance": is_full_f10,
        "receivables": receivables,
        "receivables_yoy": receivables_yoy,
        "inventory": inventory,
        "inventory_yoy": inventory_yoy,
        "other_rece": other_rece,
        "other_rece_yoy": other_rece_yoy,
        "prepayment": prepayment,
        "prepayment_yoy": prepayment_yoy,
        "cip": cip,
        "prev_cip": prev_cip,
        "fixed_asset": fixed_asset,
        "revenue": revenue,
        "revenue_yoy": revenue_yoy,
        "gross_margin": gross_margin,
        "prev_gross_margin": prev_gross_margin,
        "net_margin": net_margin,
        "impairment_loss": impairment_loss,
        "opex_ratio": opex_ratio,
        "prev_opex_ratio": prev_opex_ratio,
        "sga_ratio": sga_ratio,
        "prev_sga_ratio": prev_sga_ratio,
        "rd_ratio": rd_ratio,
        "interest_expense": interest_expense,
        "interest_income": interest_income,
        "net_profit": net_profit,
        "prev_net_profit": prev_net_profit,
        "net_profit_yoy": net_profit_yoy,
        "deduct_profit": deduct_profit,
        "prev_deduct_profit": prev_deduct_profit,
        "deduct_profit_yoy": deduct_profit_yoy,
        "annual_history": annual_history,
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "roic": roic,
        "roe": roe,
        "bvps": bvps,
        "ttm_dps": round(ttm_dps, 4),
        "payout_ratio": payout_ratio,
        "payout_year": payout_year,
    }


def fetch_or_load_fundamentals(
    conn: sqlite3.Connection,
    codes: list[str],
    force_refresh: bool = False,
) -> dict[str, dict[str, Any]]:
    """Load cached F10 fundamentals from SQLite (7-day TTL, schema v3) and fetch missing/stale stocks politely."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS stock_fundamentals (
            code TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        )
        """
    )
    conn.commit()

    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(days=CACHE_TTL_DAYS)
    cached: dict[str, dict[str, Any]] = {}
    stale_codes: list[str] = []

    rows = conn.execute("SELECT code, payload_json, fetched_at FROM stock_fundamentals").fetchall()
    by_code = {r["code"]: r for r in rows}

    for code in codes:
        r = by_code.get(code)
        if not force_refresh and r:
            try:
                ts = datetime.strptime(r["fetched_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                payload = json.loads(r["payload_json"])
                if ts >= cutoff and payload.get("ok") and int(payload.get("schema_version", 1)) >= 3:
                    cached[code] = payload
                    continue
            except Exception:
                pass
        stale_codes.append(code)

    if stale_codes:
        logger.info("Fetching Eastmoney F10 three statements for %d/%d stocks...", len(stale_codes), len(codes))
        fetched_now = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {pool.submit(fetch_stock_f10_bundle, c): c for c in stale_codes}
            for fut in as_completed(futs):
                code = futs[fut]
                try:
                    data = fut.result()
                    if data.get("ok"):
                        cached[code] = data
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO stock_fundamentals (code, payload_json, fetched_at)
                            VALUES (?, ?, ?)
                            """,
                            (code, json.dumps(data, ensure_ascii=False), fetched_now),
                        )
                    elif code in by_code:
                        cached[code] = json.loads(by_code[code]["payload_json"])
                    else:
                        cached[code] = {"ok": False, "code": code}
                except Exception as exc:
                    logger.warning("F10 fetch failed for %s: %s", code, exc)
                    if code in by_code:
                        cached[code] = json.loads(by_code[code]["payload_json"])
                    else:
                        cached[code] = {"ok": False, "code": code}
        conn.commit()
    else:
        logger.info("Using cached SQLite F10 fundamentals for all %d constituents", len(codes))

    return cached


def estimate_stock_wacc(
    cn10y: float,
    ann_vol_60d: float | None,
    debt_ratio: float | None,
    pb: float | None,
) -> dict[str, Any]:
    """Port of estimateStockWacc() from investment-rules-dashboard for A-shares."""
    rf = cn10y
    erp = 5.5
    tax = 0.25
    mkt_vol = 22.0

    has_vol = ann_vol_60d is not None and ann_vol_60d > 2.0
    raw_beta = (0.75 * (ann_vol_60d / mkt_vol) + 0.25) if (has_vol and ann_vol_60d is not None) else 1.0
    beta = round(max(0.65, min(1.65, raw_beta)), 2)
    ke = round(rf + beta * erp, 1)

    wd = 0.20
    debt_spread = 1.6
    weight_note = "按常规 20% 债务权重估算"
    if debt_ratio is not None and 0 <= debt_ratio < 98:
        L = debt_ratio / 100.0
        B = max(0.05, 1.0 - L)
        pb_val = pb if (pb is not None and pb > 0.2) else 1.5
        E = B * pb_val
        D = 0.55 * L
        wd = max(0.02, min(0.75, D / (E + D)))
        debt_spread = 1.2 if debt_ratio < 40 else (1.8 if debt_ratio < 65 else 2.8)
        weight_note = f"结合负债率 {debt_ratio:.1f}% 与 PB {pb_val:.1f}x 推算债务权重 {round(wd * 100)}%"

    we = 1.0 - wd
    kd_after_tax = (rf + debt_spread) * (1.0 - tax)
    wacc = round(we * ke + wd * kd_after_tax, 1)
    basis = (
        f"中债10Y {rf:.2f}% + 风险溢价 {erp}% × 波动系数β {beta}"
        f"{f'（60日年化波动 {ann_vol_60d:.1f}%）' if (has_vol and ann_vol_60d is not None) else ''}"
        f" → 股权成本 {ke:.1f}%；{weight_note}，加权估算资金成本 WACC ≈ {wacc:.1f}%。"
    )
    return {"wacc": wacc, "ke": ke, "beta": beta, "basis": basis}


def evaluate_stock_safety(
    constituent: dict[str, Any],
    fin: dict[str, Any],
    price: float,
    ann_vol_60d: float | None,
    cn10y: float,
    cn30y: float,
    business_profiles: dict[str, Any],
    quote_pb: float | None = None,
) -> dict[str, Any]:
    """Run exact 6-Factor + 4-Fraud-Red-Flag audit + Dividend/30Y Bond Spread + Business Logic."""
    code = constituent["code"]
    ok_fin = bool(fin and fin.get("ok"))

    factors: list[dict[str, Any]] = []
    frauds: list[dict[str, Any]] = []

    # ---- Factor 0 (Weight 20): 欠债不多（资产负债率 < 60%）----
    debt_ratio = fin.get("debt_ratio") if ok_fin else None
    if debt_ratio is not None:
        passed = debt_ratio < 60.0
        factors.append(
            {
                "id": "debt_ratio",
                "title": "欠债不多",
                "short_rule": "负债率 < 60%",
                "weight": 20,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": f"达标 · {debt_ratio:.0f}%" if passed else f"偏高 · {debt_ratio:.0f}%",
                "reason": (
                    f"资产负债率 {debt_ratio:.1f}%（低于 60% 安全线），整体债务压力可控。"
                    if passed
                    else f"资产负债率 {debt_ratio:.1f}%（高于 60% 警戒线），行业下行或融资收紧期偿债压力偏大。"
                ),
            }
        )
    else:
        factors.append(
            {
                "id": "debt_ratio",
                "title": "欠债不多",
                "short_rule": "负债率 < 60%",
                "weight": 20,
                "passed": False,
                "status": "info",
                "badge": "未披露",
                "reason": "暂未拉取到最新资产负债率数据，可点 F10 复核。",
            }
        )

    # ---- Factor 1 (Weight 20): 手里有真现金（现金 ≥ 有息债）----
    cash = fin.get("cash") if ok_fin else None
    interest_debt = fin.get("interest_debt", 0.0) if ok_fin else 0.0
    has_debt_detail = bool(fin.get("has_debt_detail")) if ok_fin else False
    monetary = fin.get("monetary_funds") if ok_fin else None
    total_liab = fin.get("total_liab") if ok_fin else None

    if cash is not None and has_debt_detail:
        net_cash = cash - interest_debt
        passed = net_cash >= 0
        factors.append(
            {
                "id": "net_cash",
                "title": "手里有真现金",
                "short_rule": "现金 ≥ 有息债",
                "weight": 20,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": "净现金" if passed else "现金不够还债",
                "reason": (
                    f"货币资金及理财 {_fmt_amt(cash)} ＞ 有息负债 {_fmt_amt(interest_debt)}，净现金 +{_fmt_amt(net_cash)}，家底厚实。"
                    if passed
                    else f"货币资金及理财 {_fmt_amt(cash)} ＜ 有息负债 {_fmt_amt(interest_debt)}，净负债 {_fmt_amt(abs(net_cash))}，需关注借新还旧压力。"
                ),
            }
        )
    elif monetary is not None and total_liab and total_liab > 0:
        cov = (monetary / total_liab) * 100.0
        passed = cov >= 40.0
        factors.append(
            {
                "id": "net_cash",
                "title": "手里有真现金",
                "short_rule": "现金 ≥ 有息债",
                "weight": 20,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": "现金充裕" if passed else "现金偏紧",
                "reason": f"货币资金 {_fmt_amt(monetary)}，覆盖总负债 {_fmt_amt(total_liab)} 的 {cov:.0f}%。",
            }
        )
    else:
        factors.append(
            {
                "id": "net_cash",
                "title": "手里有真现金",
                "short_rule": "现金 ≥ 有息债",
                "weight": 20,
                "passed": False,
                "status": "info",
                "badge": "暂未拉到",
                "reason": "暂未获取到货币资金与有息负债明细。",
            }
        )

    # ---- Factor 2 (Weight 18): 赚回来的是真钱（自由现金流 ≥ 0）----
    ocf = fin.get("ocf") if ok_fin else None
    capex = fin.get("capex") if ok_fin else None
    fcf = fin.get("fcf") if ok_fin else None
    if ocf is not None:
        if fcf is not None and capex is not None:
            passed = ocf > 0 and fcf >= 0
            badge = "达标" if passed else ("资本开支大" if ocf > 0 else "经营失血")
            reason = (
                f"经营净流入 {_fmt_amt(ocf)}，扣除建厂买设备 {_fmt_amt(capex)} 后自由现金流 +{_fmt_amt(fcf)}，赚回的是真钱。"
                if passed
                else (
                    f"经营净流入 {_fmt_amt(ocf)}，但资本开支 {_fmt_amt(capex)}，自由现金流 {_fmt_amt(fcf)}（重资产投入期）。"
                    if ocf > 0
                    else f"经营现金流为负（{_fmt_amt(ocf)}），主业没收回真金白银，警惕纸面利润！"
                )
            )
            factors.append(
                {
                    "id": "fcf",
                    "title": "赚回来的是真钱",
                    "short_rule": "自由现金流 ≥ 0",
                    "weight": 18,
                    "passed": passed,
                    "status": "pass" if passed else "fail",
                    "badge": badge,
                    "reason": reason,
                }
            )
        else:
            passed = ocf > 0
            factors.append(
                {
                    "id": "fcf",
                    "title": "赚回来的是真钱",
                    "short_rule": "自由现金流 ≥ 0",
                    "weight": 18,
                    "passed": passed,
                    "status": "pass" if passed else "fail",
                    "badge": "经营为正" if passed else "经营失血",
                    "reason": (
                        f"经营现金流净流入 +{_fmt_amt(ocf)}，主业能回血。"
                        if passed
                        else f"经营现金流为负（{_fmt_amt(ocf)}），主业失血。"
                    ),
                }
            )
    else:
        factors.append(
            {
                "id": "fcf",
                "title": "赚回来的是真钱",
                "short_rule": "自由现金流 ≥ 0",
                "weight": 18,
                "passed": False,
                "status": "info",
                "badge": "暂未拉到",
                "reason": "暂未获取到最新现金流量表。",
            }
        )

    # ---- Factor 3 (Weight 14): 花钱有节制（三费率稳定）----
    opex = fin.get("opex_ratio") if ok_fin else None
    prev_opex = fin.get("prev_opex_ratio") if ok_fin else None
    sga = fin.get("sga_ratio") if ok_fin else None
    prev_sga = fin.get("prev_sga_ratio") if ok_fin else None
    rd = fin.get("rd_ratio") if ok_fin else None
    if opex is not None:
        rd_note = f"（含研发 {rd:.1f}%）" if rd is not None else ""
        if prev_opex is not None:
            delta = opex - prev_opex
            sga_delta = (sga - prev_sga) if (sga is not None and prev_sga is not None) else delta
            passed = sga_delta <= 3.0 and delta <= 5.0 and (sga if sga is not None else opex) < 45.0
            factors.append(
                {
                    "id": "opex",
                    "title": "花钱有节制",
                    "short_rule": "费用率稳定",
                    "weight": 14,
                    "passed": passed,
                    "status": "pass" if passed else "fail",
                    "badge": f"稳定 · {opex:.1f}%" if passed else f"偏高 · {opex:.1f}%",
                    "reason": (
                        f"三项费用率 {opex:.1f}%{rd_note}，较去年同期({prev_opex:.1f}%)变动 {delta:+.1f}个百分点，开销克制。"
                        if passed
                        else f"三项费用率升至 {opex:.1f}%{rd_note}，较去年同期({prev_opex:.1f}%)变动 {delta:+.1f}个百分点，开销偏重。"
                    ),
                }
            )
        else:
            base_r = sga if sga is not None else opex
            passed = base_r < 35.0
            factors.append(
                {
                    "id": "opex",
                    "title": "花钱有节制",
                    "short_rule": "费用率稳定",
                    "weight": 14,
                    "passed": passed,
                    "status": "pass" if passed else "fail",
                    "badge": f"达标 · {opex:.1f}%" if passed else f"偏高 · {opex:.1f}%",
                    "reason": f"销售+管理+研发费用率 {opex:.1f}%{rd_note}，{'处于合理控制范围' if passed else '销管开销偏高'}。",
                }
            )
    else:
        factors.append(
            {
                "id": "opex",
                "title": "花钱有节制",
                "short_rule": "费用率稳定",
                "weight": 14,
                "passed": False,
                "status": "info",
                "badge": "未披露",
                "reason": "当前财报未单列销售/管理费用明细。",
            }
        )

    # ---- Factor 4 (Weight 14): 靠主业持续赚钱（扣非利润）----
    deduct = fin.get("deduct_profit") if ok_fin else None
    deduct_yoy = fin.get("deduct_profit_yoy") if ok_fin else None
    net_p = fin.get("net_profit") if ok_fin else None
    net_p_yoy = fin.get("net_profit_yoy") if ok_fin else None
    if deduct is not None:
        share = ((deduct / net_p) * 100.0) if (net_p is not None and net_p > 0) else None
        if deduct <= 0:
            passed = False
            badge = "主业亏损"
            reason = f"扣非净利润为负（{_fmt_amt(deduct)}），主营业务承压。"
        elif share is not None and share < 70.0:
            passed = False
            badge = f"靠补贴 · {round(share)}%"
            reason = f"扣非净利 {_fmt_amt(deduct)} 仅占归母净利({_fmt_amt(net_p)})的 {round(share)}%，超三成依赖非经常性收益。"
        elif deduct_yoy is not None and deduct_yoy <= -30.0:
            passed = False
            badge = f"大跌 · {deduct_yoy:.0f}%"
            reason = f"扣非净利 {_fmt_amt(deduct)}，同比下滑 {deduct_yoy:.1f}%，主业盈利明显承压。"
        else:
            passed = True
            badge = f"达标{f' · {deduct_yoy:+.0f}%' if deduct_yoy is not None else ''}"
            reason = (
                f"扣非净利 {_fmt_amt(deduct)}"
                f"{f'（同比 {_fmt_pct_sign(deduct_yoy)}）' if deduct_yoy is not None else ''}"
                f"{f'，占归母净利 {min(120, round(share))}%' if share is not None else ''}，踏实靠主业赚钱。"
            )
        factors.append(
            {
                "id": "deduct_profit",
                "title": "靠主业持续赚钱",
                "short_rule": "扣非利润扎实",
                "weight": 14,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": badge,
                "reason": reason,
            }
        )
    elif net_p is not None:
        passed = net_p > 0 and (net_p_yoy is None or net_p_yoy > -30.0)
        factors.append(
            {
                "id": "deduct_profit",
                "title": "靠主业持续赚钱",
                "short_rule": "扣非利润扎实",
                "weight": 14,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": "盈利稳" if passed else "盈利承压",
                "reason": f"归母净利润 {_fmt_amt(net_p)}（同比 {_fmt_pct_sign(net_p_yoy)}）。",
            }
        )
    else:
        factors.append(
            {
                "id": "deduct_profit",
                "title": "靠主业持续赚钱",
                "short_rule": "扣非利润扎实",
                "weight": 14,
                "passed": False,
                "status": "info",
                "badge": "暂未拉到",
                "reason": "暂未获取到扣非净利润数据。",
            }
        )

    # ---- Factor 5 (Weight 14): 家底扎实（商誉 < 15%净资产）----
    parent_eq = fin.get("parent_equity") if ok_fin else None
    has_gw = bool(fin.get("has_goodwill")) if ok_fin else False
    gw = max(0.0, fin.get("goodwill") or 0.0) if ok_fin else 0.0
    if has_gw and parent_eq and parent_eq > 0:
        gw_ratio = (gw / parent_eq) * 100.0
        passed = gw_ratio < 15.0
        badge = "零商誉" if gw == 0 else (f"达标 · {gw_ratio:.1f}%" if passed else f"偏高 · {gw_ratio:.0f}%")
        reason = (
            "账面商誉为 0，无高溢价并购留下的商誉减值隐患。"
            if gw == 0
            else (
                f"商誉 {_fmt_amt(gw)}，仅占净资产 {gw_ratio:.1f}%（低于 15% 安全线），家底扎实。"
                if passed
                else f"商誉 {_fmt_amt(gw)}，占净资产 {gw_ratio:.1f}%（超过 15% 警戒线），警惕商誉减值风险。"
            )
        )
        factors.append(
            {
                "id": "goodwill",
                "title": "家底扎实",
                "short_rule": "商誉 < 15%净资产",
                "weight": 14,
                "passed": passed,
                "status": "pass" if passed else "fail",
                "badge": badge,
                "reason": reason,
            }
        )
    else:
        factors.append(
            {
                "id": "goodwill",
                "title": "家底扎实",
                "short_rule": "商誉 < 15%净资产",
                "weight": 14,
                "passed": False,
                "status": "info",
                "badge": "暂未拉到",
                "reason": "暂未获取到商誉与净资产数据。",
            }
        )

    # =====================================================================
    # 4 Financial Fraud Red Flags (一票否决)
    # =====================================================================
    ta = fin.get("total_assets") if ok_fin else None

    # Fraud 0: 存贷双高
    if monetary is not None and ta and ta > 0 and has_debt_detail:
        cash_pct = (monetary / ta) * 100.0
        debt_pct = (interest_debt / ta) * 100.0
        ie = fin.get("interest_expense")
        ii = fin.get("interest_income")
        int_bad = (ie > (ii * 1.5)) if (ie is not None and ie > 0 and ii is not None) else True
        trig = cash_pct >= 25.0 and debt_pct >= 20.0 and int_bad
        frauds.append(
            {
                "id": "cash_debt_high",
                "title": "账面有大钱还借高息债",
                "label": "存贷双高",
                "triggered": trig,
                "status": "red" if trig else "safe",
                "badge": "触发红灯" if trig else "安全",
                "reason": (
                    f"货币资金 {_fmt_amt(monetary)}（占总资产 {cash_pct:.1f}%），同时背负 {_fmt_amt(interest_debt)} 有息债（占 {debt_pct:.1f}%），高度警惕现金受限或虚构！"
                    if trig
                    else f"货币资金占总资产 {cash_pct:.1f}%，有息负债占 {debt_pct:.1f}%，未见存贷双高异常。"
                ),
            }
        )
    else:
        frauds.append(
            {
                "id": "cash_debt_high",
                "title": "账面有大钱还借高息债",
                "label": "存贷双高",
                "triggered": False,
                "status": "info",
                "badge": "未披露",
                "reason": "暂未获取到货币资金与有息负债完整明细。",
            }
        )

    # Fraud 1: 应收/存货暴增 (> 营收增速 1.5倍)
    rev_yoy = fin.get("revenue_yoy") if ok_fin else None
    rec = fin.get("receivables") if ok_fin else None
    rec_yoy = fin.get("receivables_yoy") if ok_fin else None
    inv = fin.get("inventory") if ok_fin else None
    inv_yoy = fin.get("inventory_yoy") if ok_fin else None
    if rev_yoy is not None and (rec_yoy is not None or inv_yoy is not None):
        bads: list[str] = []
        for lbl, amt, yoy in (("应收账款", rec, rec_yoy), ("存货", inv, inv_yoy)):
            if yoy is None:
                continue
            material = (amt / ta >= 0.05) if (ta and ta > 0 and amt is not None) else True
            fast = yoy > 15.0 and ((yoy > max(rev_yoy * 1.5, rev_yoy + 15.0)) if rev_yoy > 0 else yoy > 20.0)
            if material and fast:
                bads.append(f"{lbl}同比 {_fmt_pct_sign(yoy)}（{_fmt_amt(amt)}）")
        trig = len(bads) > 0
        frauds.append(
            {
                "id": "rece_inv_surge",
                "title": "欠条/库存跑赢营收1.5倍",
                "label": "应收/存货暴增",
                "triggered": trig,
                "status": "red" if trig else "safe",
                "badge": "触发红灯" if trig else "安全",
                "reason": (
                    f"营收同比 {_fmt_pct_sign(rev_yoy)}，但{'、'.join(bads)}大幅跑赢营收（超1.5倍警戒线），警惕赊销压货！"
                    if trig
                    else f"营收同比 {_fmt_pct_sign(rev_yoy)}"
                    f"{f'，应收同比 {_fmt_pct_sign(rec_yoy)}' if rec_yoy is not None else ''}"
                    f"{f'，存货同比 {_fmt_pct_sign(inv_yoy)}' if inv_yoy is not None else ''}，未见赊销压货异常。"
                ),
            }
        )
    else:
        frauds.append(
            {
                "id": "rece_inv_surge",
                "title": "欠条/库存跑赢营收1.5倍",
                "label": "应收/存货暴增",
                "triggered": False,
                "status": "info",
                "badge": "未披露",
                "reason": "暂缺去年同期应收/存货同比数据。",
            }
        )

    # Fraud 2: 其他应收或预付款异常
    or_amt = fin.get("other_rece") if ok_fin else None
    pp_amt = fin.get("prepayment") if ok_fin else None
    or_yoy = fin.get("other_rece_yoy") if ok_fin else None
    pp_yoy = fin.get("prepayment_yoy") if ok_fin else None
    if ta and ta > 0 and (or_amt is not None or pp_amt is not None):
        o_v = max(0.0, or_amt or 0.0)
        p_v = max(0.0, pp_amt or 0.0)
        combo_pct = ((o_v + p_v) / ta) * 100.0
        or_surge = or_yoy is not None and or_yoy > 80.0 and (o_v / ta >= 0.03)
        pp_surge = pp_yoy is not None and pp_yoy > 80.0 and (p_v / ta >= 0.03)
        trig = combo_pct >= 10.0 or or_surge or pp_surge
        frauds.append(
            {
                "id": "other_rece_surge",
                "title": "其他应收或预付款暴增",
                "label": "其他应收异常",
                "triggered": trig,
                "status": "red" if trig else "safe",
                "badge": "触发红灯" if trig else "安全",
                "reason": (
                    f"其他应收({_fmt_amt(o_v)}) + 预付款({_fmt_amt(p_v)}) 占总资产 {combo_pct:.1f}%，警惕占资或资金体外循环！"
                    if trig
                    else f"其他应收 {_fmt_amt(o_v)}、预付款 {_fmt_amt(p_v)}，合计仅占总资产 {combo_pct:.1f}%，无异常。"
                ),
            }
        )
    elif ok_fin and fin.get("has_full_balance"):
        frauds.append(
            {
                "id": "other_rece_surge",
                "title": "其他应收或预付款暴增",
                "label": "其他应收异常",
                "triggered": False,
                "status": "safe",
                "badge": "安全",
                "reason": "最新完整资产负债表未单列大额其他应收款或预付款，无异常占资迹象。",
            }
        )
    else:
        frauds.append(
            {
                "id": "other_rece_surge",
                "title": "其他应收或预付款暴增",
                "label": "其他应收异常",
                "triggered": False,
                "status": "info",
                "badge": "未披露",
                "reason": "财报未单列其他应收款/预付款项。",
            }
        )

    # Fraud 3: 在建工程长期不转固
    cip = fin.get("cip") if ok_fin else None
    prev_cip = fin.get("prev_cip") if ok_fin else None
    fa = fin.get("fixed_asset") if ok_fin else None
    if ta and ta > 0 and (cip is not None or fa is not None):
        c_v = max(0.0, cip or 0.0)
        f_v = max(0.0, fa or 0.0)
        cip_to_a = (c_v / ta) * 100.0
        cip_to_fa = (c_v / f_v * 100.0) if f_v > 0 else (999.0 if c_v > 0 else 0.0)
        stagnant = (c_v >= prev_cip * 0.9) if (prev_cip is not None and prev_cip > 0) else True
        trig = (cip_to_a >= 10.0 and cip_to_fa >= 40.0 and stagnant) or (cip_to_a >= 15.0 and cip_to_fa >= 80.0)
        frauds.append(
            {
                "id": "cip_stagnant",
                "title": "在建工程长期不转固",
                "label": "在建工程不转固",
                "triggered": trig,
                "status": "red" if trig else "safe",
                "badge": "触发红灯" if trig else "安全",
                "reason": (
                    f"在建工程 {_fmt_amt(c_v)}（占总资产 {cip_to_a:.1f}%、相当于固定资产 {min(999, round(cip_to_fa))}%），警惕拖延折旧虚增利润！"
                    if trig
                    else f"在建工程 {_fmt_amt(c_v)}（占总资产 {cip_to_a:.1f}%），固定资产 {_fmt_amt(f_v)}，未见长期不转固异常。"
                ),
            }
        )
    else:
        frauds.append(
            {
                "id": "cip_stagnant",
                "title": "在建工程长期不转固",
                "label": "在建工程不转固",
                "triggered": False,
                "status": "info",
                "badge": "未披露",
                "reason": "财报未单列在建工程科目。",
            }
        )

    # ---- PB Ratio (Below-NAV Detection) & ROIC vs Dynamic WACC ----
    bvps = fin.get("bvps") if ok_fin else None
    pb_raw = (
        quote_pb
        if (quote_pb is not None and quote_pb > 0)
        else ((price / bvps) if (bvps and bvps > 0 and price > 0) else None)
    )
    pb_ratio = round(pb_raw, 2) if (pb_raw is not None and pb_raw > 0) else None
    is_below_net_asset = bool(pb_ratio is not None and 0 < pb_ratio < 1.0)
    wacc_info = estimate_stock_wacc(cn10y, ann_vol_60d, debt_ratio, pb_ratio)
    wacc = wacc_info["wacc"]

    roic_raw = fin.get("roic") if ok_fin else None
    roe_raw = fin.get("roe") if ok_fin else None
    if roic_raw is not None and roic_raw != 0:
        ret_rate = round(roic_raw, 1)
        ret_source = "ROIC"
    elif roe_raw is not None and roe_raw != 0:
        ret_rate = round(roe_raw, 1)
        ret_source = "ROE"
    else:
        ret_rate = None
        ret_source = None

    roic_spread = round(ret_rate - wacc, 1) if ret_rate is not None else None

    # ---- Final Verdict & Score (exact 1:1 with evalFundamentals) ----
    raw_score = sum(f["weight"] for f in factors if f["passed"])
    pass_count = sum(1 for f in factors if f["passed"])
    missed = [f["title"] for f in factors if not f["passed"]]
    triggered_frauds = [f["label"] for f in frauds if f["triggered"]]
    red_count = len(triggered_frauds)

    if red_count > 0:
        final_score = 0
        level = "danger"
        verdict_pill = "触发红灯 · 一票否决"
        verdict_title = "存在财务排雷红灯，严禁向下补仓"
        verdict_advice = f"触发红灯（{'、'.join(triggered_frauds)}）。无论跌多便宜都应先核实公告与财报细节，绝不盲目抄底。"
    elif raw_score < 70 or (roic_spread is not None and roic_spread <= -0.3):
        final_score = raw_score
        level = "warning"
        verdict_pill = "体检偏弱 · 谨慎看待"
        verdict_title = "基本面或赚钱效率未过安全线"
        miss_note = f"（未达标：{'、'.join(missed)}）" if missed else ""
        sp_note = "，且赚钱效率跑输资金成本" if (roic_spread is not None and roic_spread <= -0.3) else ""
        verdict_advice = f"得分 {raw_score}/100{miss_note}{sp_note}。这类标的宜结合行业周期与趋势观察，不宜越跌越补。"
    elif roic_spread is not None and roic_spread < 0.3:
        final_score = raw_score
        level = "warning"
        verdict_pill = "基本面尚可 · 回报打平"
        verdict_title = "财报稳健但赚钱效率仅与成本打平"
        verdict_advice = f"得分 {raw_score}/100，无造假红灯，但{ret_source}与资金成本基本打平（差值 {roic_spread:+.1f}%），建议严守估值安全边际。"
    else:
        final_score = raw_score
        level = "safe"
        verdict_pill = "安全过关 · 质地扎实"
        verdict_title = "基本面六要素达标且无造假红灯"
        sp_str = f"，赚钱效率跑赢资金成本 +{roic_spread:.1f}%" if roic_spread is not None else ""
        verdict_advice = f"得分 {raw_score}/100{sp_str}，财报健康无红灯，具备长期跟踪与分批配置底气。"

    # ---- Dividend Yield, Annual Payout Ratio, and Spread vs 30Y China Gov Bond ----
    ttm_dps = fin.get("ttm_dps", 0.0) if ok_fin else 0.0
    if ttm_dps > 0 and price > 0:
        div_yield_live = round((ttm_dps / price) * 100.0, 2)
    else:
        div_yield_live = round(float(constituent.get("dividend_yield", 0.0)), 2)

    payout_ratio = fin.get("payout_ratio") if ok_fin else None
    payout_year = fin.get("payout_year") if ok_fin else None

    spread_30y = round(div_yield_live - cn30y, 2)
    if spread_30y >= 1.5:
        spread_label = "高股息安全垫厚"
    elif spread_30y > 0:
        spread_label = "跑赢30Y国债"
    elif spread_30y > -1.0:
        spread_label = "略低于30Y国债"
    else:
        spread_label = "偏成长低息"

    business = resolve_business_logic(constituent, business_profiles)
    ownership = classify_ownership(
        actual_controller=fin.get("actual_controller") if ok_fin else None,
        controlling_shareholder=fin.get("controlling_shareholder") if ok_fin else None,
        controller_ratio=fin.get("controller_ratio") if ok_fin else None,
    )

    anomalies = detect_stock_anomalies(
        constituent=constituent,
        fin=fin,
        div_yield_live=div_yield_live,
        payout_ratio=payout_ratio,
        payout_year=payout_year,
    )
    critical_anomaly_count = sum(1 for a in anomalies if a["severity"] == "critical")
    warning_anomaly_count = sum(1 for a in anomalies if a["severity"] == "warning")
    info_anomaly_count = sum(1 for a in anomalies if a["severity"] == "info")

    return {
        "code": code,
        "report_label": fin.get("report_label", "基期核验") if ok_fin else "基期核验",
        "source": fin.get("source", "静态基期") if ok_fin else "静态基期",
        "ownership_type": ownership["type"],
        "ownership_label": ownership["label"],
        "actual_controller": ownership["actual_controller"],
        "controlling_shareholder": ownership["controlling_shareholder"],
        "controller_ratio": ownership["controller_ratio"],
        "ownership_summary": ownership["summary"],
        "score": final_score,
        "raw_score": raw_score,
        "level": level,  # "safe" | "warning" | "danger"
        "verdict_pill": verdict_pill,
        "verdict_title": verdict_title,
        "verdict_advice": verdict_advice,
        "pass_count": pass_count,
        "red_count": red_count,
        "roic": ret_rate,
        "roic_source": ret_source,
        "wacc": wacc,
        "roic_spread": roic_spread,
        "wacc_basis": wacc_info["basis"],
        "pb_ratio": pb_ratio,
        "bvps": round(bvps, 2) if (bvps is not None and bvps > 0) else None,
        "is_below_net_asset": is_below_net_asset,
        "dividend_yield": div_yield_live,
        "ttm_dps": ttm_dps,
        "payout_ratio": payout_ratio,
        "payout_year": payout_year,
        "cn30y_yield": round(cn30y, 2),
        "spread_30y": spread_30y,
        "spread_label": spread_label,
        "anomalies": anomalies,
        "anomaly_count": len(anomalies),
        "critical_anomaly_count": critical_anomaly_count,
        "warning_anomaly_count": warning_anomaly_count,
        "info_anomaly_count": info_anomaly_count,
        "anomaly_scan_dimensions": list(ANOMALY_SCAN_DIMENSIONS),
        "factors": factors,
        "frauds": frauds,
        "business": business,
        "f10_url": build_f10_url(code),
    }


_CENTRAL_SOE_KEYWORDS: tuple[str, ...] = (
    "国务院国有资产监督管理委员会",
    "国务院国资委",
    "国务院",
    "中华人民共和国财政部",
    "财政部",
    "中央汇金",
    "中国国新",
    "中国诚通",
    "中国科学院",
    "中国工程院",
    "教育部",
    "国家国防科技工业局",
    # Direct central-SOE parent groups when Eastmoney lists the group itself as actual controller
    "中国机械工业集团",
    "招商局集团",
    "中国国家铁路集团",
    "中国东方航空集团",
    "中国移动通信集团",
    "中国信息通信科技集团",
    "中国电信集团",
    "中国联合网络通信集团",
    "中国建筑集团",
    "中国铁路工程集团",
    "中国铁建",
    "中国电力建设集团",
    "中国能源建设集团",
    "中国化学工程集团",
    "中国远洋海运集团",
    "中国中车集团",
    "中国长江三峡集团",
    "国家开发投资集团",
    "国家电网",
    "中国南方电网",
    "中国电气装备集团",
    "新兴际华集团",
    "中国保利集团",
    "中国电子信息产业集团",
    "中国航天",
    "中国核工业",
    "中国广核",
    "国家能源投资集团",
    "中国华能",
    "中国华电",
    "中国大唐",
    "国家电力投资集团",
    "中国石油",
    "中国石化",
    "中国海洋石油",
    "中国航空",
    "中国兵器",
    "中国船舶",
    "中国邮政",
    "中信集团",
    "光大集团",
)

_LOCAL_SOE_KEYWORDS: tuple[str, ...] = (
    "国有资产监督管理",
    "国资委",
    "国资局",
    "国有资产管理",
    "人民政府",
    "财政厅",
    "财政局",
    "省政府",
    "市政府",
    "区政府",
    "管委会",
)


def classify_ownership(
    actual_controller: str | None,
    controlling_shareholder: str | None = None,
    controller_ratio: float | None = None,
) -> dict[str, Any]:
    """Classify A-share actual controller into 央企 / 国企 / 民企 / 无实控 with transparent attribution."""
    ctrl = (actual_controller or "").strip()
    holder = (controlling_shareholder or "").strip()
    ratio = round(controller_ratio, 2) if controller_ratio is not None else None

    if not ctrl or ctrl in ("无", "无实际控制人", "--", "-"):
        summary = (
            f"无实际控制人（第一大/控股股东：{holder}）"
            if holder
            else "无实际控制人（股权结构均衡分散）"
        )
        return {
            "type": "public",
            "label": "无实控",
            "actual_controller": "无实际控制人",
            "controlling_shareholder": holder or None,
            "controller_ratio": ratio,
            "summary": summary,
        }

    if any(kw in ctrl for kw in _CENTRAL_SOE_KEYWORDS):
        summary = f"{ctrl}" + (f"（控股股东：{holder}）" if holder and holder != ctrl else "")
        return {
            "type": "central_soe",
            "label": "央企",
            "actual_controller": ctrl,
            "controlling_shareholder": holder or None,
            "controller_ratio": ratio,
            "summary": summary,
        }

    if any(kw in ctrl for kw in _LOCAL_SOE_KEYWORDS):
        summary = f"{ctrl}" + (f"（控股股东：{holder}）" if holder and holder != ctrl else "")
        return {
            "type": "local_soe",
            "label": "国企",
            "actual_controller": ctrl,
            "controlling_shareholder": holder or None,
            "controller_ratio": ratio,
            "summary": summary,
        }

    summary = f"自然人/民营实控：{ctrl}" + (
        f"（控股股东：{holder}）" if holder and holder != ctrl else ""
    )
    return {
        "type": "private",
        "label": "民企",
        "actual_controller": ctrl,
        "controlling_shareholder": holder or None,
        "controller_ratio": ratio,
        "summary": summary,
    }


ANOMALY_SCAN_DIMENSIONS: tuple[str, ...] = (
    "跨年/当期亏损",
    "净利暴增与低基数失真",
    "营收/利润断崖下滑",
    "主业与非经常性背离",
    "利润与经营现金流背离",
    "毛利率剧烈异动",
    "大额资产/信用减值",
    "一年内短期偿债悬崖",
    "透支分红/假高股息陷阱",
    "低PE周期顶/高PE透支",
)

_SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}
_SEVERITY_LABELS = {
    "critical": "高危硬伤",
    "warning": "异常变动",
    "info": "防误判提示",
}


def _make_anomaly(
    *,
    aid: str,
    category: str,
    severity: str,
    title: str,
    metric: str,
    evidence: str,
    action_tip: str,
) -> dict[str, str]:
    return {
        "id": aid,
        "category": category,
        "severity": severity,
        "severity_label": _SEVERITY_LABELS[severity],
        "title": title,
        "metric": metric,
        "evidence": evidence,
        "action_tip": action_tip,
    }


def detect_stock_anomalies(
    constituent: dict[str, Any],
    fin: dict[str, Any],
    div_yield_live: float,
    payout_ratio: float | None,
    payout_year: str | None,
) -> list[dict[str, str]]:
    """Scan 10 forensic, multi-year, cash, dividend, and valuation trap dimensions.

    Designed to complement (not duplicate) the 6 fundamental factors & 4 fraud red flags,
    translating subtle accounting/valuation traps into plain-Chinese triage alerts.
    """
    if not fin or not fin.get("ok"):
        return []

    anomalies: list[dict[str, str]] = []
    report_label = fin.get("report_label") or "最新一期"
    net_p = fin.get("net_profit")
    prev_net_p = fin.get("prev_net_profit")
    net_p_yoy = fin.get("net_profit_yoy")
    deduct = fin.get("deduct_profit")
    deduct_yoy = fin.get("deduct_profit_yoy")
    rev_yoy = fin.get("revenue_yoy")
    ocf = fin.get("ocf")
    monetary = fin.get("monetary_funds")
    short_debt = fin.get("short_debt")
    has_debt_detail = bool(fin.get("has_debt_detail"))
    gross_margin = fin.get("gross_margin")
    prev_gross_margin = fin.get("prev_gross_margin")
    impairment = fin.get("impairment_loss")
    parent_eq = fin.get("parent_equity")
    annual_history: list[dict[str, Any]] = fin.get("annual_history") or []
    pe_ttm = _num(constituent.get("pe_ttm"))

    # ------------------------------------------------------------------
    # 1. 上年或当期亏损 / 连续亏损 / 财务大洗澡基数陷阱
    # ------------------------------------------------------------------
    prev_yr = annual_history[0] if len(annual_history) >= 1 else None
    prev2_yr = annual_history[1] if len(annual_history) >= 2 else None
    prev_yr_loss = bool(prev_yr and prev_yr.get("net_profit") is not None and prev_yr["net_profit"] < 0)
    prev2_yr_loss = bool(prev2_yr and prev2_yr.get("net_profit") is not None and prev2_yr["net_profit"] < 0)
    prev_yr_deduct_loss = bool(
        prev_yr and prev_yr.get("deduct_profit") is not None and prev_yr["deduct_profit"] < 0
    )
    cur_loss = bool(net_p is not None and net_p < 0)
    cur_deduct_loss = bool(deduct is not None and deduct < 0)

    if cur_loss and prev_yr_loss and prev_yr is not None:
        anomalies.append(
            _make_anomaly(
                aid="annual_or_current_loss",
                category="跨期盈利",
                severity="critical",
                title="上年与当期连续亏损",
                metric=f"{prev_yr['year']}亏 · 当期亏",
                evidence=(
                    f"{prev_yr['year']}年报归母净利 {_fmt_amt(prev_yr['net_profit'])}，"
                    f"{report_label}继续亏损 {_fmt_amt(net_p)}，盈利能力持续恶化。"
                ),
                action_tip="连续亏损标的传统市盈率(PE)已失效且面临退市/融资稀释风险，小白切勿仅凭股价低就抄底。",
            )
        )
    elif prev_yr_loss and prev_yr is not None:
        consec_note = (
            f"（且 {prev2_yr['year']}年报亦亏损 {_fmt_amt(prev2_yr['net_profit'])}）"
            if (prev2_yr_loss and prev2_yr is not None)
            else ""
        )
        anomalies.append(
            _make_anomaly(
                aid="annual_or_current_loss",
                category="跨期盈利",
                severity="critical",
                title=f"上年({prev_yr['year']})发生亏损",
                metric=f"{prev_yr['year']}年 {_fmt_amt(prev_yr['net_profit'])}",
                evidence=(
                    f"{prev_yr['year']}年报归母净利为负（{_fmt_amt(prev_yr['net_profit'])}）{consec_note}，"
                    f"{report_label}归母净利 {_fmt_amt(net_p)}。"
                ),
                action_tip="上年亏损会导致今年同比增速与PE严重失真（常见于周期谷底或“财务大洗澡”），需至少核实2个季度扣非稳定转正再评估。",
            )
        )
    elif cur_loss:
        anomalies.append(
            _make_anomaly(
                aid="annual_or_current_loss",
                category="跨期盈利",
                severity="critical",
                title=f"当期({report_label})转亏",
                metric=f"归母 {_fmt_amt(net_p)}",
                evidence=(
                    f"{report_label}归母净利跌入亏损（{_fmt_amt(net_p)}）"
                    f"{f'，扣非净利 {_fmt_amt(deduct)}' if deduct is not None else ''}。"
                ),
                action_tip="业绩由盈转亏往往伴随行业拐点或大额减值，建议先翻看当期公告查明亏损是周期性还是一次性计提。",
            )
        )
    elif prev_yr_deduct_loss and prev_yr is not None:
        anomalies.append(
            _make_anomaly(
                aid="annual_or_current_loss",
                category="跨期盈利",
                severity="warning",
                title=f"上年({prev_yr['year']})主业扣非亏损",
                metric=f"上年扣非 {_fmt_amt(prev_yr['deduct_profit'])}",
                evidence=(
                    f"{prev_yr['year']}年报账面微利 {_fmt_amt(prev_yr['net_profit'])}，但剔除补贴/卖资产后主业扣非实亏 {_fmt_amt(prev_yr['deduct_profit'])}。"
                ),
                action_tip="上年主业实际在亏钱，今年同比数据基数偏虚，看业绩要以「扣非净利绝对额」为准而非表观增速。",
            )
        )

    # ------------------------------------------------------------------
    # 2. 净利润增长异常（暴增 / 低基数扭亏 / 净利增速远超营收）
    # ------------------------------------------------------------------
    if net_p is not None and net_p > 0:
        prev_was_loss_or_tiny = prev_net_p is not None and prev_net_p <= 0
        if prev_was_loss_or_tiny:
            anomalies.append(
                _make_anomaly(
                    aid="profit_surge_distortion",
                    category="增速失真",
                    severity="warning",
                    title="去年同期亏损导致今年表观暴增",
                    metric="扭亏 · 基数极低",
                    evidence=(
                        f"去年同期归母净利亏损 {_fmt_amt(prev_net_p)}，{report_label}扭亏至 {_fmt_amt(net_p)}"
                        f"{f'（同期营收同比 {_fmt_pct_sign(rev_yoy)}）' if rev_yoy is not None else ''}。"
                    ),
                    action_tip="从亏损到盈利的同比百分比没有参考意义，重点看营收是否在同步扩张以及毛利率是否真正修复。",
                )
            )
        elif net_p_yoy is not None and net_p_yoy >= 80.0:
            rev_modest = rev_yoy is not None and rev_yoy < 25.0
            huge_gap = rev_yoy is not None and (net_p_yoy >= max(rev_yoy * 3.0, rev_yoy + 60.0))
            if rev_modest:
                anomalies.append(
                    _make_anomaly(
                        aid="profit_surge_distortion",
                        category="增速失真",
                        severity="warning",
                        title="净利润异常暴增，营收并未同步放大",
                        metric=f"净利+{net_p_yoy:.0f}% vs 营收{_fmt_pct_sign(rev_yoy)}",
                        evidence=(
                            f"{report_label}归母净利同比 {_fmt_pct_sign(net_p_yoy)}，但营收仅 {_fmt_pct_sign(rev_yoy)}"
                            f"{f'（扣非同比 {_fmt_pct_sign(deduct_yoy)}）' if deduct_yoy is not None else ''}，增速出现明显剪刀差。"
                        ),
                        action_tip="利润涨得比收入快好几倍，常源于去年低基数、降本或一次性收益，切忌按此增速线性外推明年利润。",
                    )
                )
            elif huge_gap or net_p_yoy >= 120.0:
                sev = "warning" if net_p_yoy >= 200.0 else "info"
                anomalies.append(
                    _make_anomaly(
                        aid="profit_surge_distortion",
                        category="增速失真",
                        severity=sev,
                        title="业绩弹性暴增 · 防景气高点线性外推",
                        metric=f"净利+{net_p_yoy:.0f}% vs 营收{_fmt_pct_sign(rev_yoy)}",
                        evidence=(
                            f"{report_label}归母净利同比 +{net_p_yoy:.1f}%、营收同比 {_fmt_pct_sign(rev_yoy)}，利润弹性远高于常态增速。"
                        ),
                        action_tip="爆发式高增长往往伴随行业涨价或扩产周期，需警惕订单见顶后估值与业绩“戴维斯双杀”，不宜把爆发年当常态估价。",
                    )
                )

    # ------------------------------------------------------------------
    # 3. 营收或利润断崖式下滑（防盲目接飞刀）
    # ------------------------------------------------------------------
    if not cur_loss:
        rev_drop_hard = rev_yoy is not None and rev_yoy <= -15.0
        prof_drop_hard = (net_p_yoy is not None and net_p_yoy <= -35.0) or (
            deduct_yoy is not None and deduct_yoy <= -40.0
        )
        prof_halved = (net_p_yoy is not None and net_p_yoy <= -45.0) or (
            deduct_yoy is not None and deduct_yoy <= -50.0
        )
        if rev_drop_hard and prof_drop_hard:
            anomalies.append(
                _make_anomaly(
                    aid="earnings_cliff",
                    category="业绩失速",
                    severity="critical",
                    title="营收与利润双双断崖下滑",
                    metric=f"营收{rev_yoy:.0f}% · 净利{_fmt_pct_sign(net_p_yoy)}",
                    evidence=(
                        f"{report_label}营收同比 {_fmt_pct_sign(rev_yoy)}，归母净利同比 {_fmt_pct_sign(net_p_yoy)}"
                        f"{f'（扣非 {_fmt_pct_sign(deduct_yoy)}）' if deduct_yoy is not None else ''}，需求与盈利同步收缩。"
                    ),
                    action_tip="量价齐跌说明行业或竞争力正处下行通道，不要因为股价回撤大就急着补仓，需等待单季营收企稳拐点。",
                )
            )
        elif prof_halved:
            worst_lbl = "扣非净利" if (deduct_yoy is not None and (net_p_yoy is None or deduct_yoy < net_p_yoy)) else "归母净利"
            worst_val = deduct_yoy if worst_lbl == "扣非净利" else net_p_yoy
            anomalies.append(
                _make_anomaly(
                    aid="earnings_cliff",
                    category="业绩失速",
                    severity="critical",
                    title=f"{worst_lbl}近乎腰斩",
                    metric=f"{worst_lbl} {worst_val:.0f}%",
                    evidence=(
                        f"{report_label}归母净利同比 {_fmt_pct_sign(net_p_yoy)}"
                        f"{f'、扣非同比 {_fmt_pct_sign(deduct_yoy)}' if deduct_yoy is not None else ''}"
                        f"{f'（营收 {_fmt_pct_sign(rev_yoy)}）' if rev_yoy is not None else ''}，盈利大幅缩水。"
                    ),
                    action_tip="净利润腰斩会让动态市盈率翻倍，原来的估值锚已失效，需重新核实下跌是否由不可逆的行业降价引起。",
                )
            )
        elif rev_yoy is not None and rev_yoy <= -20.0:
            anomalies.append(
                _make_anomaly(
                    aid="earnings_cliff",
                    category="业绩失速",
                    severity="warning",
                    title="营业收入显著萎缩超两成",
                    metric=f"营收 {rev_yoy:.1f}%",
                    evidence=(
                        f"{report_label}营收同比下滑 {rev_yoy:.1f}%，下游订单或产品价格面临明显压力。"
                    ),
                    action_tip="营收是利润的源头；即便短期靠压费用保住利润，若营收持续萎缩也难以支撑长期上涨。",
                )
            )

    # ------------------------------------------------------------------
    # 4. 主业扣非与账面利润严重背离（含正/负双向非经常性）
    # ------------------------------------------------------------------
    if net_p is not None and net_p > 0 and deduct is not None:
        if cur_deduct_loss:
            anomalies.append(
                _make_anomaly(
                    aid="non_recurring_gap",
                    category="利润质量",
                    severity="critical",
                    title="账面盈利但主业扣非实际亏损",
                    metric=f"扣非 {_fmt_amt(deduct)}",
                    evidence=(
                        f"{report_label}归母净利看似盈利 {_fmt_amt(net_p)}，但扣除政府补助、卖资产等非经常项后主业实亏 {_fmt_amt(deduct)}。"
                    ),
                    action_tip="这是典型“表观盈利幻觉”：主营业务不赚钱全靠外快粉饰，小白极易被正的PE迷惑，务必高度回避。",
                )
            )
        else:
            non_rec_share = ((net_p - deduct) / net_p) * 100.0
            if non_rec_share >= 35.0:
                anomalies.append(
                    _make_anomaly(
                        aid="non_recurring_gap",
                        category="利润质量",
                        severity="warning",
                        title="超三成利润依赖非经常性外快",
                        metric=f"非经常占 {non_rec_share:.0f}%",
                        evidence=(
                            f"{report_label}归母净利 {_fmt_amt(net_p)}，扣非净利仅 {_fmt_amt(deduct)}，约 {non_rec_share:.0f}% 来自补贴、理财或处置资产。"
                        ),
                        action_tip="非经常性收益明年未必再有，估值时应把这部分水分挤掉，按扣非净利润重新算真实市盈率。",
                    )
                )
            elif deduct > net_p * 1.4 and (deduct - net_p) >= 5e7:
                anomalies.append(
                    _make_anomaly(
                        aid="non_recurring_gap",
                        category="利润质量",
                        severity="info",
                        title="一次性非经常损失压低了表观利润",
                        metric=f"扣非高于归母 {((deduct / net_p) - 1) * 100:.0f}%",
                        evidence=(
                            f"{report_label}主业扣非净利达 {_fmt_amt(deduct)}，明显高于表观归母净利 {_fmt_amt(net_p)}。"
                        ),
                        action_tip="说明当期有一笔非主业的一次性损失（如公允价值波动或资产处置）拖累了账面数字，主业其实比表面更健康，别被错杀误导。",
                    )
                )

    # ------------------------------------------------------------------
    # 5. 利润与经营现金流背离（区分年报结构性失血 vs 季报年底回款季节性）
    # ------------------------------------------------------------------
    is_interim = any(k in report_label for k in ("一季报", "中报", "三季报"))
    debt_ratio = fin.get("debt_ratio")
    if net_p is not None and net_p >= 5e7 and ocf is not None:
        if ocf < 0:
            severe_bleed = (not is_interim) or (abs(ocf) >= net_p * 1.2 and (debt_ratio is None or debt_ratio >= 55.0))
            if severe_bleed:
                anomalies.append(
                    _make_anomaly(
                        aid="profit_cash_divergence",
                        category="现金质量",
                        severity="critical",
                        title="账面赚钱但经营现金流倒流",
                        metric=f"OCF {_fmt_amt(ocf)}",
                        evidence=(
                            f"{report_label}账面归母净利 +{_fmt_amt(net_p)}，但经营现金流净额为负（{_fmt_amt(ocf)}），赚的钱没回到公司账户。"
                        ),
                        action_tip="利润为正但大额失血且杠杆偏高，需高度警惕回款恶化、垫资扩张或纸面利润，务必核实年报现金流。",
                    )
                )
            else:
                anomalies.append(
                    _make_anomaly(
                        aid="profit_cash_divergence",
                        category="现金质量",
                        severity="info",
                        title="当期现金流为负 · 关注年底回款节奏",
                        metric=f"{report_label} OCF {_fmt_amt(ocf)}",
                        evidence=(
                            f"{report_label}归母净利 +{_fmt_amt(net_p)}，但经营现金流净额暂为 {_fmt_amt(ocf)}（电网/基建类企业常见年底集中结算）。"
                        ),
                        action_tip="若是电网、基建或政企订单行业，多在四季度集中收款；若年报现金流仍为负则属于真隐患。",
                    )
                )
        else:
            ocf_ratio = ocf / net_p
            ratio_limit = 0.30 if is_interim else 0.50
            if ocf_ratio < ratio_limit:
                anomalies.append(
                    _make_anomaly(
                        aid="profit_cash_divergence",
                        category="现金质量",
                        severity="warning",
                        title="利润收现偏弱（净现比过低）",
                        metric=f"净现比 {ocf_ratio:.2f}x",
                        evidence=(
                            f"{report_label}归母净利 {_fmt_amt(net_p)}，经营现金流仅 {_fmt_amt(ocf)}，每赚1元纸面利润只收回 {ocf_ratio:.2f}元现金。"
                        ),
                        action_tip="健康公司年化净现比通常≥0.8；长期偏低意味着利润大量沉淀在应收账款或存货里，要盯紧回款节奏。",
                    )
                )

    # ------------------------------------------------------------------
    # 6. 毛利率剧烈跳水或异常飙升（护城河体温计）
    # ------------------------------------------------------------------
    if gross_margin is not None and prev_gross_margin is not None:
        gm_delta = gross_margin - prev_gross_margin
        if gm_delta <= -5.0:
            anomalies.append(
                _make_anomaly(
                    aid="gross_margin_shock",
                    category="盈利能力",
                    severity="warning",
                    title="毛利率同比剧烈跳水",
                    metric=f"毛利率 {gm_delta:+.1f}pct",
                    evidence=(
                        f"{report_label}销售毛利率由去年同期的 {prev_gross_margin:.1f}% 降至 {gross_margin:.1f}%（骤降 {abs(gm_delta):.1f} 个百分点）。"
                    ),
                    action_tip="毛利率大幅下滑往往意味着行业打响价格战、产品降价或上游原材料飙升，需确认护城河是否受损。",
                )
            )
        elif gm_delta >= 8.0:
            anomalies.append(
                _make_anomaly(
                    aid="gross_margin_shock",
                    category="盈利能力",
                    severity="info",
                    title="毛利率同比异常飙升",
                    metric=f"毛利率 +{gm_delta:.1f}pct",
                    evidence=(
                        f"{report_label}销售毛利率由去年同期的 {prev_gross_margin:.1f}% 飙升至 {gross_margin:.1f}%（上升 {gm_delta:.1f} 个百分点）。"
                    ),
                    action_tip="毛利率短期大涨需分辨是「高端新品放量」还是「周期品/原料短期红利」，后者往往难以长期维持。",
                )
            )

    # ------------------------------------------------------------------
    # 7. 大额资产或信用减值吞噬利润（坏账/存货/商誉爆雷前兆）
    # ------------------------------------------------------------------
    if impairment is not None and impairment >= 5e7:
        imp_to_profit = (impairment / abs(net_p)) if (net_p is not None and abs(net_p) >= 1e7) else None
        imp_to_eq = (impairment / parent_eq) if (parent_eq is not None and parent_eq > 0) else None
        if (imp_to_profit is not None and imp_to_profit >= 0.25) or (imp_to_eq is not None and imp_to_eq >= 0.025):
            metric_txt = (
                f"减值 {_fmt_amt(impairment)} (占净利{min(999, round(imp_to_profit * 100))}%)"
                if imp_to_profit is not None
                else f"减值 {_fmt_amt(impairment)}"
            )
            anomalies.append(
                _make_anomaly(
                    aid="impairment_shock",
                    category="资产质量",
                    severity="warning",
                    title="大额资产/信用减值吞噬利润",
                    metric=metric_txt,
                    evidence=(
                        f"{report_label}计提资产与信用减值合计约 {_fmt_amt(impairment)}"
                        f"{f'，相当于同期净利润的 {min(999, round(imp_to_profit * 100))}%' if imp_to_profit is not None else ''}。"
                    ),
                    action_tip="大额减值通常来自应收坏账、存货跌价或商誉减值，且常在年报集中出清；需确认是否还有未计提完的包袱。",
                )
            )

    # ------------------------------------------------------------------
    # 8. 一年内短期偿债悬崖（将当期经营现金流年化至12个月，与1年内短债同口径对比）
    # ------------------------------------------------------------------
    ocf_ann_mult = 4.0 if "一季报" in report_label else (2.0 if "中报" in report_label else (4.0 / 3.0 if "三季报" in report_label else 1.0))
    ann_ocf = (ocf * ocf_ann_mult) if ocf is not None else None
    fcf = fin.get("fcf")
    if has_debt_detail and monetary is not None and short_debt is not None and short_debt >= 1e8:
        cash_to_short = monetary / short_debt
        cash_plus_ocf_cov = (monetary + max(0.0, ann_ocf or 0.0)) / short_debt
        ocf_self_cov = (ann_ocf / short_debt) if (ann_ocf is not None and ann_ocf > 0) else 0.0
        strong_cash_cow = bool(fcf is not None and fcf > 0 and ocf_self_cov >= 0.75)

        if cash_to_short < 0.95 and not (ann_ocf is not None and ann_ocf > 0 and cash_plus_ocf_cov >= 1.2):
            if strong_cash_cow:
                if cash_to_short < 0.5:
                    anomalies.append(
                        _make_anomaly(
                            aid="short_debt_cliff",
                            category="短期偿债",
                            severity="info",
                            title="短债滚存模式 · 靠充沛现金流覆盖",
                            metric=f"现金短债比 {cash_to_short:.2f}x · 造血强",
                            evidence=(
                                f"账面货币资金 {_fmt_amt(monetary)} 低于一年内短债 {_fmt_amt(short_debt)}，但年化经营回款约 {_fmt_amt(ann_ocf)} 且自由现金流为正（+{_fmt_amt(fcf)}）。"
                            ),
                            action_tip="水电、公用事业与优质央企常刻意少留闲置现金、滚动低息超短融来提升资金效率，属稳健滚存而非流动性危机。",
                        )
                    )
            elif cash_to_short < 0.6 and (ann_ocf is None or ann_ocf <= 0 or cash_plus_ocf_cov < 0.9):
                anomalies.append(
                    _make_anomaly(
                        aid="short_debt_cliff",
                        category="短期偿债",
                        severity="critical",
                        title="短期偿债悬崖（现金与回款均难覆盖短债）",
                        metric=f"现金短债比 {cash_to_short:.2f}x",
                        evidence=(
                            f"账面货币资金 {_fmt_amt(monetary)}，但一年内到期有息短债高达 {_fmt_amt(short_debt)}（覆盖率 {cash_to_short * 100:.0f}%），叠加年化经营回款仍不足覆盖。"
                        ),
                        action_tip="一年内集中到期的硬债务远超账面现金与造血能力，高度依赖银行续贷或再融资，需严防流动性紧张或增发摊薄。",
                    )
                )
            else:
                anomalies.append(
                    _make_anomaly(
                        aid="short_debt_cliff",
                        category="短期偿债",
                        severity="warning",
                        title="账面现金低于一年内到期短债",
                        metric=f"现金短债比 {cash_to_short:.2f}x",
                        evidence=(
                            f"货币资金 {_fmt_amt(monetary)} 低于一年内到期短债 {_fmt_amt(short_debt)}（覆盖率 {cash_to_short * 100:.0f}%），现金与年化经营回款合计覆盖 {cash_plus_ocf_cov:.2f} 倍。"
                        ),
                        action_tip="安全线一般看现金短债比≥1.0；央国企融资顺畅风险较低，民企则需重点留意资金链与续贷节奏。",
                    )
                )

    # ------------------------------------------------------------------
    # 9. 透支分红 / 假高股息陷阱
    # ------------------------------------------------------------------
    if payout_ratio is not None and payout_ratio > 100.0:
        anomalies.append(
            _make_anomaly(
                aid="dividend_overdraft",
                category="分红持续性",
                severity="warning",
                title="分红率超100% · 警惕吃老本分红",
                metric=f"{payout_year or '上'}年分红率 {payout_ratio:.0f}%",
                evidence=(
                    f"{payout_year or '上一完整'}年度现金分红总额超过当年归母净利润（分红率 {payout_ratio:.1f}%），超出部分需动用留存现金或举债。"
                ),
                action_tip="分红超过当年所赚利润不可长期持续（除非账面净现金极其充裕），别把一次性特别高息当成永久年金。",
            )
        )
    elif div_yield_live >= 4.0 and (
        (net_p_yoy is not None and net_p_yoy <= -20.0)
        or (deduct_yoy is not None and deduct_yoy <= -25.0)
    ):
        anomalies.append(
            _make_anomaly(
                aid="dividend_overdraft",
                category="分红持续性",
                severity="warning",
                title="警惕“假高股息”：利润下滑恐砍分红",
                metric=f"股息 {div_yield_live:.1f}% · 净利{_fmt_pct_sign(net_p_yoy)}",
                evidence=(
                    f"当前静态股息率虽达 {div_yield_live:.2f}%，但该数字按历史派息算，而{report_label}净利润同比已下滑 {_fmt_pct_sign(net_p_yoy)}。"
                ),
                action_tip="高股息常见于股价大跌之后；若今年利润缩水，来年分红金额大概率同步下调，切忌“贪了股息亏了本金”。",
            )
        )

    # ------------------------------------------------------------------
    # 10. 低PE周期顶陷阱 / 高PE业绩透支
    # ------------------------------------------------------------------
    if pe_ttm is not None:
        if 0 < pe_ttm <= 12.0 and rev_yoy is not None and rev_yoy <= -5.0 and net_p_yoy is not None and net_p_yoy <= -15.0:
            anomalies.append(
                _make_anomaly(
                    aid="valuation_trap",
                    category="估值错觉",
                    severity="info",
                    title="警惕“低PE周期陷阱”",
                    metric=f"PE {pe_ttm:.1f}x · 业绩下行",
                    evidence=(
                        f"静态市盈率仅 {pe_ttm:.1f} 倍看似很便宜，但营收({_fmt_pct_sign(rev_yoy)})与净利({_fmt_pct_sign(net_p_yoy)})已同步走弱。"
                    ),
                    action_tip="周期股在景气顶点时PE最低、最像便宜货；一旦利润继续回落，低PE会迅速被动抬高，应结合PB与行业供需位置判断。",
                )
            )
        elif pe_ttm >= 60.0 and ((rev_yoy is not None and rev_yoy < 15.0) or (net_p_yoy is not None and net_p_yoy < 0)):
            anomalies.append(
                _make_anomaly(
                    aid="valuation_trap",
                    category="估值错觉",
                    severity="warning",
                    title="高PE估值透支 · 增速难以匹配",
                    metric=f"PE {pe_ttm:.1f}x",
                    evidence=(
                        f"当前估值高达 {pe_ttm:.1f} 倍PE，但最新营收同比 {_fmt_pct_sign(rev_yoy)}、净利同比 {_fmt_pct_sign(net_p_yoy)}，业绩兑现度偏弱。"
                    ),
                    action_tip="高估值对业绩容错率极低，一旦增速不及预期极易出现估值回撤，小白切忌在缺乏安全边际时重仓追涨。",
                )
            )

    anomalies.sort(key=lambda a: _SEVERITY_RANK.get(a["severity"], 9))
    return anomalies

