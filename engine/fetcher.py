"""Multi-source A-share market data fetcher (Section 3.1 & 3.3).

Sources:
- Real-time / EOD snapshot: Tencent primary (qt.gtimg.cn, 50/batch) -> Eastmoney fallback -> Sina fallback.
- Historical daily K-lines (HFQ + Unadjusted + Corporate Actions): Tencent fqkline primary -> Eastmoney fallback.
- Intraday 1m synchronous series (for 5m replay + true synchronous OHLC): Tencent minute/query.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import logging
import random
import time
from typing import Any

import requests

from .config import HTTP_HEADERS, TENCENT_BATCH_SIZE, eastmoney_secid, tencent_symbol
from .divisor import parse_tencent_fh_content

logger = logging.getLogger(__name__)


@dataclass
class QuoteSnapshot:
    code: str
    name: str
    price: float
    prev_close: float
    open: float
    high: float
    low: float
    amount_yuan: float
    turnover_pct: float
    float_mcap_yi: float
    total_mcap_yi: float
    trade_date: str
    pb: float | None = None
    is_suspended: bool = False
    source: str = "tencent"


def _create_session() -> requests.Session:
    s = requests.Session()
    s.headers.update(HTTP_HEADERS)
    return s


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or val == "" or val == "-":
            return default
        f = float(val)
        return f if f == f else default  # NaN guard
    except (ValueError, TypeError):
        return default


def _parse_tencent_date(ts_str: str) -> str:
    """Parse '20261218161455' -> '2026-12-18'."""
    digits = "".join(ch for ch in str(ts_str) if ch.isdigit())
    if len(digits) >= 8:
        return f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}"
    return ""


def fetch_tencent_quotes(codes: list[str], timeout: float = 10.0) -> dict[str, QuoteSnapshot]:
    """Fetch batch snapshots from qt.gtimg.cn in 50-stock chunks."""
    session = _create_session()
    results: dict[str, QuoteSnapshot] = {}

    for i in range(0, len(codes), TENCENT_BATCH_SIZE):
        batch = codes[i : i + TENCENT_BATCH_SIZE]
        q_str = ",".join(tencent_symbol(c) for c in batch)
        url = f"https://qt.gtimg.cn/q={q_str}"
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="ignore")

        for line in text.strip().splitlines():
            if '="' not in line:
                continue
            payload = line.split('="', 1)[1].rstrip('";')
            fields = payload.split("~")
            if len(fields) < 46:
                continue
            code = fields[2].strip()
            if not code:
                continue
            name = fields[1].strip()
            price = _safe_float(fields[3])
            prev_close = _safe_float(fields[4])
            open_p = _safe_float(fields[5])
            high_p = _safe_float(fields[33])
            low_p = _safe_float(fields[34])
            # f[37] is turnover in 万元 -> convert to 元
            amount_yuan = _safe_float(fields[37]) * 10000.0
            turnover_pct = _safe_float(fields[38])
            float_mcap_yi = _safe_float(fields[44])
            total_mcap_yi = _safe_float(fields[45])
            pb_raw = _safe_float(fields[46]) if len(fields) > 46 else 0.0
            pb_val = round(pb_raw, 2) if pb_raw > 0 else None
            trade_date = _parse_tencent_date(fields[30])

            # Suspension / dirty packet guard (Section 3.3.4)
            is_suspended = price <= 0 or open_p <= 0
            if price <= 0 and prev_close > 0:
                price = prev_close
            if open_p <= 0:
                open_p = prev_close if prev_close > 0 else price
            if high_p <= 0:
                high_p = max(open_p, price)
            if low_p <= 0:
                low_p = min(open_p, price)

            results[code] = QuoteSnapshot(
                code=code,
                name=name,
                price=price,
                prev_close=prev_close if prev_close > 0 else price,
                open=open_p,
                high=high_p,
                low=low_p,
                amount_yuan=amount_yuan,
                turnover_pct=turnover_pct,
                float_mcap_yi=float_mcap_yi,
                total_mcap_yi=total_mcap_yi,
                trade_date=trade_date,
                pb=pb_val,
                is_suspended=is_suspended,
                source="tencent",
            )
        if i + TENCENT_BATCH_SIZE < len(codes):
            time.sleep(0.15)
    return results


def fetch_eastmoney_quotes(codes: list[str], timeout: float = 10.0) -> dict[str, QuoteSnapshot]:
    """Fallback 1: Eastmoney batch snapshot (fltt=2 returns direct float values)."""
    session = _create_session()
    session.headers["Referer"] = "https://quote.eastmoney.com/"
    results: dict[str, QuoteSnapshot] = {}

    for i in range(0, len(codes), TENCENT_BATCH_SIZE):
        batch = codes[i : i + TENCENT_BATCH_SIZE]
        secids = ",".join(eastmoney_secid(c) for c in batch)
        url = "https://push2.eastmoney.com/api/qt/ulist.np/get"
        params = {
            "fltt": "2",
            "invt": "2",
            "fields": "f12,f14,f2,f18,f17,f15,f16,f6,f8,f21,f20,f23",
            "secids": secids,
        }
        resp = session.get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        diff = resp.json().get("data", {}).get("diff", []) or []
        for row in diff:
            code = str(row.get("f12", "")).strip()
            if not code:
                continue
            price = _safe_float(row.get("f2"))
            prev_close = _safe_float(row.get("f18"))
            open_p = _safe_float(row.get("f17"))
            high_p = _safe_float(row.get("f15"))
            low_p = _safe_float(row.get("f16"))
            pb_raw = _safe_float(row.get("f23"))
            pb_val = round(pb_raw, 2) if pb_raw > 0 else None
            is_suspended = price <= 0
            if price <= 0 and prev_close > 0:
                price = prev_close
            if open_p <= 0:
                open_p = prev_close if prev_close > 0 else price
            results[code] = QuoteSnapshot(
                code=code,
                name=str(row.get("f14", "")),
                price=price,
                prev_close=prev_close if prev_close > 0 else price,
                open=open_p,
                high=high_p if high_p > 0 else max(open_p, price),
                low=low_p if low_p > 0 else min(open_p, price),
                amount_yuan=_safe_float(row.get("f6")),
                turnover_pct=_safe_float(row.get("f8")),
                float_mcap_yi=_safe_float(row.get("f21")) / 1e8,
                total_mcap_yi=_safe_float(row.get("f20")) / 1e8,
                trade_date="",
                pb=pb_val,
                is_suspended=is_suspended,
                source="eastmoney",
            )
        time.sleep(0.25 + random.uniform(0.05, 0.15))
    return results


def fetch_sina_quotes(codes: list[str], timeout: float = 10.0) -> dict[str, QuoteSnapshot]:
    """Fallback 2: Sina batch snapshot (requires Referer: https://finance.sina.com.cn)."""
    session = _create_session()
    session.headers["Referer"] = "https://finance.sina.com.cn"
    results: dict[str, QuoteSnapshot] = {}

    for i in range(0, len(codes), TENCENT_BATCH_SIZE):
        batch = codes[i : i + TENCENT_BATCH_SIZE]
        q_str = ",".join(tencent_symbol(c) for c in batch)
        url = f"https://hq.sinajs.cn/list={q_str}"
        resp = session.get(url, timeout=timeout)
        resp.raise_for_status()
        text = resp.content.decode("gbk", errors="ignore")
        for line in text.strip().splitlines():
            if '="' not in line:
                continue
            head, body = line.split('="', 1)
            code = head.split("_")[-1][2:]
            fields = body.rstrip('";').split(",")
            if len(fields) < 32:
                continue
            open_p = _safe_float(fields[1])
            prev_close = _safe_float(fields[2])
            price = _safe_float(fields[3])
            high_p = _safe_float(fields[4])
            low_p = _safe_float(fields[5])
            amount_yuan = _safe_float(fields[9])
            trade_date = fields[30].strip()
            is_suspended = price <= 0 or open_p <= 0
            if price <= 0 and prev_close > 0:
                price = prev_close
            if open_p <= 0:
                open_p = prev_close if prev_close > 0 else price
            results[code] = QuoteSnapshot(
                code=code,
                name=fields[0].strip(),
                price=price,
                prev_close=prev_close if prev_close > 0 else price,
                open=open_p,
                high=high_p if high_p > 0 else max(open_p, price),
                low=low_p if low_p > 0 else min(open_p, price),
                amount_yuan=amount_yuan,
                turnover_pct=0.0,
                float_mcap_yi=0.0,
                total_mcap_yi=0.0,
                trade_date=trade_date,
                is_suspended=is_suspended,
                source="sina",
            )
    return results


def fetch_latest_quotes(codes: list[str]) -> dict[str, QuoteSnapshot]:
    """Multi-source fallback chain: Tencent -> Eastmoney -> Sina."""
    sources = [
        ("tencent", fetch_tencent_quotes),
        ("eastmoney", fetch_eastmoney_quotes),
        ("sina", fetch_sina_quotes),
    ]
    last_err: Exception | None = None
    for name, fn in sources:
        try:
            data = fn(codes)
            if len(data) >= 95:
                return data
            logger.warning("Source %s returned only %d/%d quotes, trying fallback", name, len(data), len(codes))
        except Exception as exc:
            last_err = exc
            logger.warning("Source %s failed: %s", name, exc)
    raise RuntimeError(f"All quote sources failed. Last error: {last_err}")


def fetch_stock_history_tencent(
    code: str,
    days: int = 380,
    timeout: float = 12.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch both HFQ (后复权) and Unadjusted (不复权) daily K-lines + corporate actions from Tencent.

    Tries proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get first, then web.ifzq.gtimg.cn.
    Returns (bars, corporate_actions).
    """
    sym = tencent_symbol(code)
    session = _create_session()

    endpoints = [
        "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    ]

    def _get(fq: str) -> dict[str, Any]:
        last_exc: Exception | None = None
        for base_url in endpoints:
            url = f"{base_url}?param={sym},day,,,{days},{fq}"
            for attempt in range(2):
                try:
                    r = session.get(url, timeout=timeout)
                    r.raise_for_status()
                    data = r.json().get("data", {}).get(sym, {})
                    if data:
                        return data
                except Exception as exc:
                    last_exc = exc
                    time.sleep(0.35 * (attempt + 1) + random.uniform(0.05, 0.15))
        if last_exc:
            raise last_exc
        return {}

    hfq_payload = _get("hfq")
    time.sleep(random.uniform(0.04, 0.10))
    raw_payload = _get("")

    hfq_rows = hfq_payload.get("hfqday") or hfq_payload.get("day") or []
    raw_rows = raw_payload.get("day") or []

    raw_by_date: dict[str, list[Any]] = {}
    for row in raw_rows:
        if len(row) >= 6:
            raw_by_date[str(row[0])] = row

    bars: list[dict[str, Any]] = []
    corp_actions: list[dict[str, Any]] = []

    for row in hfq_rows:
        if len(row) < 6:
            continue
        dt = str(row[0])
        o_hfq = _safe_float(row[1])
        c_hfq = _safe_float(row[2])
        h_hfq = _safe_float(row[3])
        l_hfq = _safe_float(row[4])
        vol = _safe_float(row[5])

        r_row = raw_by_date.get(dt)
        if r_row:
            o_raw = _safe_float(r_row[1], o_hfq)
            c_raw = _safe_float(r_row[2], c_hfq)
            h_raw = _safe_float(r_row[3], h_hfq)
            l_raw = _safe_float(r_row[4], l_hfq)
        else:
            o_raw, c_raw, h_raw, l_raw = o_hfq, c_hfq, h_hfq, l_hfq

        bars.append(
            {
                "code": code,
                "trade_date": dt,
                "open_raw": o_raw,
                "close_raw": c_raw,
                "high_raw": h_raw,
                "low_raw": l_raw,
                "open_hfq": o_hfq,
                "close_hfq": c_hfq,
                "high_hfq": h_hfq,
                "low_hfq": l_hfq,
                "volume": vol,
            }
        )

        # Embedded dividend / bonus metadata in row[6]
        if len(row) > 6 and isinstance(row[6], dict):
            ev = row[6]
            fh_text = str(ev.get("FHcontent", ""))
            parsed = parse_tencent_fh_content(fh_text)
            cqr = str(ev.get("cqr") or dt)
            if parsed["cash_div"] > 0 or parsed["bonus_ratio"] > 0 or parsed["transfer_ratio"] > 0:
                corp_actions.append(
                    {
                        "code": code,
                        "effective_date": cqr,
                        "fh_content": fh_text,
                        "cash_div": parsed["cash_div"],
                        "split_ratio": round(parsed["bonus_ratio"] + parsed["transfer_ratio"], 6),
                        "bonus_ratio": parsed["bonus_ratio"],
                        "transfer_ratio": parsed["transfer_ratio"],
                    }
                )

    return bars, corp_actions


def fetch_all_histories(
    codes: list[str],
    days: int = 380,
    max_workers: int = 8,
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Concurrently fetch 380-day HFQ + unadjusted histories & corporate actions for all 100 stocks."""
    histories: dict[str, list[dict[str, Any]]] = {}
    all_actions: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fetch_stock_history_tencent, c, days): c for c in codes}
        for fut in as_completed(futures):
            code = futures[fut]
            try:
                bars, actions = fut.result()
                histories[code] = bars
                all_actions.extend(actions)
            except Exception as exc:
                logger.error("Failed to fetch history for %s: %s", code, exc)
                histories[code] = []

    return histories, all_actions


def fetch_stock_intraday_1m(code: str, timeout: float = 10.0) -> tuple[str, dict[str, tuple[float, float]]]:
    """Fetch latest trading day's 1-minute intraday prices & cumulative turnover from Tencent.

    Returns (trade_date_YYYY-MM-DD, {HHMM: (price, cum_amount_yuan)}).
    """
    sym = tencent_symbol(code)
    urls = [
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/minute/query?code={sym}",
        f"https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={sym}",
    ]
    session = _create_session()
    for url in urls:
        for attempt in range(2):
            try:
                r = session.get(url, timeout=timeout)
                r.raise_for_status()
                d = r.json().get("data", {}).get(sym, {}).get("data", {})
                raw_date = str(d.get("date", ""))
                trade_date = (
                    f"{raw_date[0:4]}-{raw_date[4:6]}-{raw_date[6:8]}"
                    if len(raw_date) == 8
                    else ""
                )
                series: dict[str, tuple[float, float]] = {}
                for item in d.get("data", []) or []:
                    parts = str(item).split()
                    if len(parts) >= 4:
                        hhmm = parts[0]
                        # Restrict to official A-share continuous + close auction hours (09:30-11:30, 13:00-15:00)
                        if ("0930" <= hhmm <= "1130") or ("1300" <= hhmm <= "1500"):
                            series[hhmm] = (_safe_float(parts[1]), _safe_float(parts[3]))
                if trade_date and series:
                    return trade_date, series
            except Exception:
                time.sleep(0.25 * (attempt + 1))
    return "", {}


def fetch_all_intraday_1m(
    codes: list[str],
    max_workers: int = 8,
) -> tuple[str, dict[str, dict[str, tuple[float, float]]]]:
    """Fetch 1-minute intraday bars for all 100 constituents on the latest trading day."""
    dates: dict[str, int] = {}
    all_series: dict[str, dict[str, tuple[float, float]]] = {}

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(fetch_stock_intraday_1m, c): c for c in codes}
        for fut in as_completed(futures):
            code = futures[fut]
            dt, series = fut.result()
            if dt and series:
                dates[dt] = dates.get(dt, 0) + 1
                all_series[code] = series

    if not dates:
        return "", {}
    majority_date = max(dates.items(), key=lambda kv: kv[1])[0]
    return majority_date, all_series
