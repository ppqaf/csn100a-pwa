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
    interest_debt = 0.0
    any_debt_field = False
    if b0:
        for k in debt_fields:
            if k in b0:
                any_debt_field = True
            val = _num(b0.get(k))
            if val is not None and val > 0:
                interest_debt += val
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

    interest_expense = _num(i0.get("FE_INTEREST_EXPENSE")) if i0 else None
    interest_income = _num(i0.get("FE_INTEREST_INCOME")) if i0 else None
    net_profit = (_num(m0.get("PARENTNETPROFIT")) if m0 else None) or (_num(i0.get("PARENT_NETPROFIT")) if i0 else None)
    net_profit_yoy = (
        (_num(m0.get("PARENTNETPROFITTZ")) if m0 else None)
        or (_num(i0.get("PARENT_NETPROFIT_YOY")) if i0 else None)
    )
    deduct_profit = (_num(m0.get("KCFJCXSYJLR")) if m0 else None) or (_num(i0.get("DEDUCT_PARENT_NETPROFIT")) if i0 else None)
    deduct_profit_yoy = (
        (_num(m0.get("KCFJCXSYJLRTZ")) if m0 else None)
        or (_num(i0.get("DEDUCT_PARENT_NETPROFIT_YOY")) if i0 else None)
    )

    ocf = _num(c0.get("NETCASH_OPERATE")) if c0 else None
    capex_raw = _num(c0.get("CONSTRUCT_LONG_ASSET")) if c0 else None
    capex = abs(capex_raw) if capex_raw is not None else None
    fcf = (ocf - capex) if (ocf is not None and capex is not None) else None

    roic = _num(m0.get("ROIC")) if m0 else None
    roe = _num(m0.get("ROEJQ")) if m0 else None
    bvps = _num(m0.get("BPS")) if m0 else None

    # Annual net profit & EPS lookup for accurate Payout Ratio (分红率)
    annual_profit_by_year: dict[str, float] = {}
    annual_eps_by_year: dict[str, float] = {}
    for mr in main_rows:
        rdt = str(mr.get("REPORT_DATE", ""))[:10]
        if rdt.endswith("-12-31"):
            yr = rdt[:4]
            p_val = _num(mr.get("PARENTNETPROFIT"))
            eps_val = _num(mr.get("EPSJB"))
            if p_val is not None:
                annual_profit_by_year[yr] = p_val
            if eps_val is not None:
                annual_eps_by_year[yr] = eps_val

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
    for yr in sorted(annual_profit_by_year.keys(), reverse=True):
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
    if payout_ratio is None and annual_profit_by_year:
        latest_yr = sorted(annual_profit_by_year.keys(), reverse=True)[0]
        if annual_profit_by_year[latest_yr] > 0:
            payout_ratio = 0.0
            payout_year = latest_yr

    return {
        "ok": True,
        "code": code,
        "source": "东财F10三大报表" if is_full_f10 else "东财财报中心",
        "report_label": _format_report_label(m0 or b0 or i0 or c0),
        "total_assets": total_assets,
        "total_liab": total_liab,
        "parent_equity": parent_equity,
        "debt_ratio": debt_ratio,
        "monetary_funds": monetary_funds,
        "cash": cash,
        "interest_debt": interest_debt,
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
        "opex_ratio": opex_ratio,
        "prev_opex_ratio": prev_opex_ratio,
        "sga_ratio": sga_ratio,
        "prev_sga_ratio": prev_sga_ratio,
        "rd_ratio": rd_ratio,
        "interest_expense": interest_expense,
        "interest_income": interest_income,
        "net_profit": net_profit,
        "net_profit_yoy": net_profit_yoy,
        "deduct_profit": deduct_profit,
        "deduct_profit_yoy": deduct_profit_yoy,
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
    """Load cached F10 fundamentals from SQLite (7-day TTL) and fetch missing/stale stocks politely."""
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
                if ts >= cutoff and payload.get("ok"):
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

    # ---- ROIC vs Dynamic WACC ----
    bvps = fin.get("bvps") if ok_fin else None
    pb = (price / bvps) if (bvps and bvps > 0 and price > 0) else None
    wacc_info = estimate_stock_wacc(cn10y, ann_vol_60d, debt_ratio, pb)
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

    return {
        "code": code,
        "report_label": fin.get("report_label", "基期核验") if ok_fin else "基期核验",
        "source": fin.get("source", "静态基期") if ok_fin else "静态基期",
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
        "dividend_yield": div_yield_live,
        "ttm_dps": ttm_dps,
        "payout_ratio": payout_ratio,
        "payout_year": payout_year,
        "cn30y_yield": round(cn30y, 2),
        "spread_30y": spread_30y,
        "spread_label": spread_label,
        "factors": factors,
        "frauds": frauds,
        "business": business,
        "f10_url": build_f10_url(code),
    }
