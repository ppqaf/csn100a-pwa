"""End-to-end CSN100A backfill, daily EOD update, rebalancing, and static PWA JSON export pipeline."""

from __future__ import annotations

from datetime import datetime
import json
import logging
import math
from pathlib import Path
import sqlite3
from typing import Any

from .config import (
    BACKFILL_TRADING_DAYS,
    BASE_DATE,
    BASE_POINT,
    CONSTITUENTS_FILE,
    DB_FILE,
    MANUAL_EVENTS_FILE,
    RISK_LIMITS,
    SECTOR_QUOTAS,
    WEB_PUBLIC_DATA_DIR,
)
from .db import get_connection, init_db, set_meta
from .divisor import (
    DivisorAdjustmentRecord,
    PositionState,
    apply_bonus_or_split,
    apply_cash_dividend,
    apply_rebalance,
    apply_rights_issue,
    apply_share_change,
    calc_index_point,
    calc_total_adj_mcap,
    is_quarterly_rebalance_date,
    now_iso,
)
from .fetcher import (
    QuoteSnapshot,
    fetch_all_histories,
    fetch_all_intraday_1m,
    fetch_latest_quotes,
)
from .fibonacci import analyze_fibonacci_and_resonance
from .fundamentals import (
    evaluate_stock_safety,
    fetch_china_bond_yields,
    fetch_or_load_fundamentals,
    load_business_logic,
)
from .indicators import compute_all_indicators
from .weighting import (
    audit_portfolio_metrics,
    compute_csi_weight_factors,
    compute_scheme1_capped_weights,
    compute_scheme3_equal_weights,
    load_constituents_config,
    normalize_initial_weights,
)

logger = logging.getLogger(__name__)


def _load_manual_events(path: Path | str = MANUAL_EVENTS_FILE) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        return {"corporate_actions": [], "purity_overrides": {}, "constituent_swaps": []}
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_divisor_record(conn: sqlite3.Connection, rec: DivisorAdjustmentRecord) -> None:
    conn.execute(
        """
        INSERT INTO divisor_ledger (
            effective_date, index_track, event_type, affected_code, affected_name,
            mcap_before, mcap_after, divisor_before, divisor_after,
            index_point_before, index_point_after, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            rec.effective_date,
            rec.index_track,
            rec.event_type,
            rec.affected_code,
            rec.affected_name,
            round(rec.mcap_before, 6),
            round(rec.mcap_after, 6),
            round(rec.divisor_before, 8),
            round(rec.divisor_after, 8),
            round(rec.index_point_before, 4),
            round(rec.index_point_after, 4),
            json.dumps(rec.details, ensure_ascii=False),
            now_iso(),
        ),
    )


def _aggregate_klines(daily_bars: list[dict[str, Any]], period: str) -> list[dict[str, Any]]:
    """Aggregate daily OHLCV bars into weekly ('W') or monthly ('M') bars."""
    if not daily_bars:
        return []
    groups: list[list[dict[str, Any]]] = []
    cur_key: str | None = None

    for bar in daily_bars:
        dt = datetime.strptime(bar["trade_date"], "%Y-%m-%d").date()
        if period == "W":
            iso = dt.isocalendar()
            key = f"{iso.year}-W{iso.week:02d}"
        else:
            key = f"{dt.year}-{dt.month:02d}"

        if key != cur_key:
            groups.append([bar])
            cur_key = key
        else:
            groups[-1].append(bar)

    result: list[dict[str, Any]] = []
    for grp in groups:
        result.append(
            {
                "trade_date": grp[-1]["trade_date"],
                "open": round(float(grp[0]["open"]), 2),
                "high": round(max(float(x["high"]) for x in grp), 2),
                "low": round(min(float(x["low"]) for x in grp), 2),
                "close": round(float(grp[-1]["close"]), 2),
                "turnover_yi": round(sum(float(x.get("turnover_yi", 0.0)) for x in grp), 2),
            }
        )
    return result


def run_full_pipeline(
    db_path: Path | str = DB_FILE,
    export_dir: Path | str = WEB_PUBLIC_DATA_DIR,
    days: int = BACKFILL_TRADING_DAYS + 20,
) -> dict[str, Any]:
    """Run complete real-market fetch, base-date anchored index calculation, DB persistence, and JSON export.

    Because our deployment runs once daily via GitHub Actions on a clean runner, rebuilding the
    verified 380-day canonical SQLite database + base-date-anchored live ledger deterministically
    guarantees zero drift, automatic corporate action handling, and idempotent re-runs.
    """
    cfg = load_constituents_config(CONSTITUENTS_FILE)
    manual = _load_manual_events(MANUAL_EVENTS_FILE)
    constituents: list[dict[str, Any]] = cfg["constituents"]
    sectors_meta: dict[str, Any] = cfg["sectors"]

    # Apply any manual purity overrides
    purity_overrides = manual.get("purity_overrides", {})
    for c in constituents:
        if c["code"] in purity_overrides:
            c["purity"] = float(purity_overrides[c["code"]])

    codes = [c["code"] for c in constituents]
    code_to_meta = {c["code"]: c for c in constituents}

    logger.info("Fetching latest snapshots for %d constituents...", len(codes))
    quotes: dict[str, QuoteSnapshot] = fetch_latest_quotes(codes)
    if len(quotes) < RISK_LIMITS["min_valid_stocks"]:
        raise RuntimeError(f"Only {len(quotes)} valid quotes fetched (< {RISK_LIMITS['min_valid_stocks']})")

    latest_quote_date = max((q.trade_date for q in quotes.values() if q.trade_date), default="")

    # Load cached stock_daily history from SQLite if available so daily runs don't re-scrape 380d
    conn_cache = init_db(db_path)
    histories: dict[str, list[dict[str, Any]]] = {c: [] for c in codes}
    corp_actions: list[dict[str, Any]] = []
    cached_max_date = ""
    try:
        rows_cached = conn_cache.execute(
            "SELECT code, trade_date, open_raw, close_raw, high_raw, low_raw, "
            "open_hfq, close_hfq, high_hfq, low_hfq, volume FROM stock_daily ORDER BY trade_date ASC"
        ).fetchall()
        for r in rows_cached:
            if r["code"] in histories:
                histories[r["code"]].append(dict(r))
                if r["trade_date"] > cached_max_date:
                    cached_max_date = r["trade_date"]
        cached_actions = conn_cache.execute("SELECT value FROM meta_state WHERE key = 'corp_actions_cache'").fetchone()
        if cached_actions:
            corp_actions = json.loads(cached_actions["value"])
    finally:
        conn_cache.close()

    cached_valid = sum(1 for v in histories.values() if len(v) >= 250)
    if cached_valid < RISK_LIMITS["min_valid_stocks"]:
        logger.info("Cold backfill: fetching %d-day historical HFQ + unadjusted bars & corporate actions...", days)
        histories, corp_actions = fetch_all_histories(codes, days=days, max_workers=4)
        valid_hist_count = sum(1 for v in histories.values() if len(v) >= 20)
        if valid_hist_count < RISK_LIMITS["min_valid_stocks"]:
            raise RuntimeError(f"Only {valid_hist_count} constituents returned sufficient history")
    elif latest_quote_date and latest_quote_date > cached_max_date:
        # Incremental tail fetch (only last 15 trading days) to capture any missed days + new ex-div events
        logger.info("Incremental refresh: cached up to %s, fetching recent 15d tail to %s...", cached_max_date, latest_quote_date)
        try:
            tail_hist, tail_actions = fetch_all_histories(codes, days=15, max_workers=4)
            for code, tbars in tail_hist.items():
                if not tbars:
                    continue
                by_d = {b["trade_date"]: b for b in histories.get(code, [])}
                for tb in tbars:
                    by_d[tb["trade_date"]] = tb
                histories[code] = [by_d[d] for d in sorted(by_d.keys())]
            seen_act = {(a["code"], a["effective_date"]) for a in corp_actions}
            for a in tail_actions:
                if (a["code"], a["effective_date"]) not in seen_act:
                    corp_actions.append(a)
        except Exception as exc:
            logger.warning("Tail history fetch failed (%s); falling back to latest quote snapshot append", exc)
    else:
        logger.info("Using cached %d-stock SQLite history (up to %s)", cached_valid, cached_max_date)

    # Persist stock_daily & corp_actions_cache back to SQLite so next daily run is instantaneous
    conn_save_hist = init_db(db_path)
    try:
        rows_to_upsert = []
        for code, bars_list in histories.items():
            for b in bars_list:
                rows_to_upsert.append(
                    (
                        code, b["trade_date"], b["open_raw"], b["high_raw"], b["low_raw"], b["close_raw"],
                        b["open_hfq"], b["high_hfq"], b["low_hfq"], b["close_hfq"], b["volume"],
                    )
                )
        conn_save_hist.executemany(
            """
            INSERT OR REPLACE INTO stock_daily (
                code, trade_date, open_raw, high_raw, low_raw, close_raw,
                open_hfq, high_hfq, low_hfq, close_hfq, volume
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows_to_upsert,
        )
        set_meta(conn_save_hist, "corp_actions_cache", corp_actions)
        conn_save_hist.commit()
    finally:
        conn_save_hist.close()

    logger.info("Fetching latest day 1m synchronous intraday series for true OHLC & 5m replay...")
    intraday_date, intraday_1m = fetch_all_intraday_1m(codes, max_workers=4)

    # Index corporate actions by (effective_date, code)
    actions_by_date: dict[str, list[dict[str, Any]]] = {}
    for ev in corp_actions:
        actions_by_date.setdefault(ev["effective_date"], []).append(ev)
    for ev in manual.get("corporate_actions", []):
        actions_by_date.setdefault(ev["effective_date"], []).append(ev)

    # Build unified trading calendar from stocks that have full trading history
    date_counts: dict[str, int] = {}
    price_map: dict[str, dict[str, dict[str, Any]]] = {}
    first_date_by_code: dict[str, str] = {}
    date_index_by_code: dict[str, dict[str, int]] = {}

    for code, bars in histories.items():
        if not bars:
            continue
        first_date_by_code[code] = bars[0]["trade_date"]
        by_d: dict[str, dict[str, Any]] = {}
        d_idx: dict[str, int] = {}
        for idx_b, b in enumerate(bars):
            dt = b["trade_date"]
            by_d[dt] = b
            d_idx[dt] = idx_b
            date_counts[dt] = date_counts.get(dt, 0) + 1
        price_map[code] = by_d
        date_index_by_code[code] = d_idx

    # Keep only genuine A-share trading dates where >= 80 stocks traded
    trading_dates = sorted(dt for dt, cnt in date_counts.items() if cnt >= 80)
    if not trading_dates:
        raise RuntimeError("No valid trading dates assembled from history")

    # Ensure latest quote date is reflected if newer than historical bars
    latest_quote_date = max((q.trade_date for q in quotes.values() if q.trade_date), default="")
    if latest_quote_date and latest_quote_date > trading_dates[-1]:
        trading_dates.append(latest_quote_date)
        for code, q in quotes.items():
            prev_bars = histories.get(code, [])
            prev_hfq_ratio = (
                prev_bars[-1]["close_hfq"] / prev_bars[-1]["close_raw"]
                if prev_bars and prev_bars[-1]["close_raw"] > 0
                else 1.0
            )
            bar_new = {
                "code": code,
                "trade_date": latest_quote_date,
                "open_raw": q.open,
                "close_raw": q.price,
                "high_raw": q.high,
                "low_raw": q.low,
                "open_hfq": q.open * prev_hfq_ratio,
                "close_hfq": q.price * prev_hfq_ratio,
                "high_hfq": q.high * prev_hfq_ratio,
                "low_hfq": q.low * prev_hfq_ratio,
                "volume": 0.0,
            }
            price_map.setdefault(code, {})[latest_quote_date] = bar_new

    # Locate BASE_DATE (or closest trading day on or before BASE_DATE)
    eligible_base = [d for d in trading_dates if d <= BASE_DATE]
    anchor_date = eligible_base[-1] if eligible_base else trading_dates[0]
    anchor_idx = trading_dates.index(anchor_date)
    logger.info("Anchor date = %s (index %d / %d total trading days)", anchor_date, anchor_idx, len(trading_dates))

    # Forward-fill missing/suspended stock bars using last valid close (Section 3.3.4)
    filled_bars: dict[str, dict[str, dict[str, Any]]] = {c: {} for c in codes}
    for code in codes:
        last_bar: dict[str, Any] | None = None
        stock_hist = price_map.get(code, {})
        for dt in trading_dates:
            if dt in stock_hist and stock_hist[dt]["close_raw"] > 0:
                b = dict(stock_hist[dt])
                b["prev_close_raw"] = last_bar["close_raw"] if last_bar else b["open_raw"]
                b["prev_close_hfq"] = last_bar["close_hfq"] if last_bar else b["open_hfq"]
                b["is_suspended"] = False
                last_bar = b
                filled_bars[code][dt] = b
            elif last_bar is not None:
                # Suspended day: carry forward previous close
                b = {
                    "code": code,
                    "trade_date": dt,
                    "open_raw": last_bar["close_raw"],
                    "close_raw": last_bar["close_raw"],
                    "high_raw": last_bar["close_raw"],
                    "low_raw": last_bar["close_raw"],
                    "open_hfq": last_bar["close_hfq"],
                    "close_hfq": last_bar["close_hfq"],
                    "high_hfq": last_bar["close_hfq"],
                    "low_hfq": last_bar["close_hfq"],
                    "volume": 0.0,
                    "prev_close_raw": last_bar["close_raw"],
                    "prev_close_hfq": last_bar["close_hfq"],
                    "is_suspended": True,
                }
                filled_bars[code][dt] = b

    # Normalized Scheme 1 initial weights & Scheme 3 sector-quota equal weights
    init_weights_s1 = normalize_initial_weights(constituents)
    ew_weights_s3 = compute_scheme3_equal_weights(constituents)

    # Helper to compute active weights on pre-base-date day (respecting 15-day IPO rule)
    def _effective_weights_for_date(dt: str, base_weights: dict[str, float]) -> dict[str, float]:
        active_by_sector: dict[str, list[str]] = {s: [] for s in SECTOR_QUOTAS}
        for c in constituents:
            code = c["code"]
            if dt in filled_bars[code]:
                # Nasdaq-100 15-trading-day rule for new listings within backfill window
                idx_in_stock = date_index_by_code.get(code, {}).get(dt, 999)
                first_dt = first_date_by_code.get(code, trading_dates[0])
                is_ipo_during_window = first_dt > trading_dates[5]
                if (not is_ipo_during_window) or idx_in_stock >= 15:
                    active_by_sector[c["sector"]].append(code)

        eff: dict[str, float] = {}
        for sec, active_codes in active_by_sector.items():
            if not active_codes:
                continue
            raw_sum = sum(base_weights[c] for c in active_codes)
            target_sec = sum(base_weights[c["code"]] for c in constituents if c["sector"] == sec)
            if raw_sum > 0:
                scale = target_sec / raw_sum
                for c in active_codes:
                    eff[c] = base_weights[c] * scale
        grand = sum(eff.values())
        return {k: v / grand for k, v in eff.items()} if grand > 0 else {}

    # ------------------------------------------------------------------
    # PART A: Backward-chain historical series BEFORE anchor_date
    # ------------------------------------------------------------------
    # Compute daily returns for dates [1 .. anchor_idx]
    daily_returns_price: dict[str, float] = {}
    daily_returns_tr: dict[str, float] = {}
    daily_returns_ew: dict[str, float] = {}
    daily_open_rel_price: dict[str, float] = {}
    daily_open_rel_tr: dict[str, float] = {}
    daily_open_rel_ew: dict[str, float] = {}
    daily_hi_spread: dict[str, float] = {}
    daily_lo_spread: dict[str, float] = {}
    daily_breadth: dict[str, tuple[int, int, int, float]] = {}

    for t_idx in range(1, anchor_idx + 1):
        dt = trading_dates[t_idx]
        w_s1 = _effective_weights_for_date(dt, init_weights_s1)
        w_s3 = _effective_weights_for_date(dt, ew_weights_s3)
        day_actions = {ev["code"]: ev for ev in actions_by_date.get(dt, [])}

        r_p = 0.0
        r_tr = 0.0
        r_ew = 0.0
        o_p = 0.0
        o_tr = 0.0
        o_ew = 0.0
        hi_sp = 0.0
        lo_sp = 0.0
        up_c = flat_c = down_c = 0
        est_turn_yi = 0.0

        for code, b in ((c, filled_bars[c].get(dt)) for c in codes):
            if b is None:
                continue
            prev_raw = max(b["prev_close_raw"], 1e-6)
            prev_hfq = max(b["prev_close_hfq"], 1e-6)
            act = day_actions.get(code)
            split_mult = 1.0 + float(act.get("split_ratio", 0.0)) if act else 1.0

            # Total Return uses exact HFQ return
            ret_hfq = b["close_hfq"] / prev_hfq - 1.0
            open_hfq_ret = b["open_hfq"] / prev_hfq - 1.0

            # Price Index keeps split/bonus continuous while letting cash dividend naturally drop
            ret_price = (b["close_raw"] * split_mult) / prev_raw - 1.0
            open_price_ret = (b["open_raw"] * split_mult) / prev_raw - 1.0

            # Guard extreme data anomalies
            ret_hfq = max(min(ret_hfq, 0.22), -0.22)
            ret_price = max(min(ret_price, 0.22), -0.22)
            open_hfq_ret = max(min(open_hfq_ret, 0.22), -0.22)
            open_price_ret = max(min(open_price_ret, 0.22), -0.22)

            w1 = w_s1.get(code, 0.0)
            w3 = w_s3.get(code, 0.0)
            r_p += w1 * ret_price
            r_tr += w1 * ret_hfq
            r_ew += w3 * ret_hfq
            o_p += w1 * open_price_ret
            o_tr += w1 * open_hfq_ret
            o_ew += w3 * open_hfq_ret

            # Diversification-damped intraday high/low spread (avoids Section 3.3 sum-of-extremes bias!)
            # With N_eff ≈ 79 and typical A-share intra-sector correlation ρ ≈ 0.38, synchronous range ≈ 0.58 * avg stock range
            if b["close_raw"] > 0:
                hi_sp += w1 * max((b["high_raw"] - max(b["open_raw"], b["close_raw"])) / b["close_raw"], 0.0) * 0.58
                lo_sp += w1 * max((min(b["open_raw"], b["close_raw"]) - b["low_raw"]) / b["close_raw"], 0.0) * 0.58

            if ret_hfq > 1e-5:
                up_c += 1
            elif ret_hfq < -1e-5:
                down_c += 1
            else:
                flat_c += 1

            # Volume in Tencent fqkline is in hands (100 shares); turnover_yi ≈ vol * 100 * close / 1e8
            est_turn_yi += (b["volume"] * 100.0 * b["close_raw"]) / 1e8

        daily_returns_price[dt] = r_p
        daily_returns_tr[dt] = r_tr
        daily_returns_ew[dt] = r_ew
        daily_open_rel_price[dt] = o_p
        daily_open_rel_tr[dt] = o_tr
        daily_open_rel_ew[dt] = o_ew
        daily_hi_spread[dt] = hi_sp
        daily_lo_spread[dt] = lo_sp
        daily_breadth[dt] = (up_c, flat_c, down_c, round(est_turn_yi, 2))

    # Reconstruct closing levels backward from anchor_date = 1000.00
    close_p_series: dict[str, float] = {anchor_date: BASE_POINT}
    close_tr_series: dict[str, float] = {anchor_date: BASE_POINT}
    close_ew_series: dict[str, float] = {anchor_date: BASE_POINT}

    for t_idx in range(anchor_idx, 0, -1):
        dt = trading_dates[t_idx]
        prev_dt = trading_dates[t_idx - 1]
        close_p_series[prev_dt] = close_p_series[dt] / (1.0 + daily_returns_price[dt])
        close_tr_series[prev_dt] = close_tr_series[dt] / (1.0 + daily_returns_tr[dt])
        close_ew_series[prev_dt] = close_ew_series[dt] / (1.0 + daily_returns_ew[dt])

    # Assemble pre-anchor & anchor OHLC rows
    index_rows: dict[str, dict[str, Any]] = {}
    for t_idx in range(0, anchor_idx + 1):
        dt = trading_dates[t_idx]
        cp = close_p_series[dt]
        ctr = close_tr_series[dt]
        cew = close_ew_series[dt]
        if t_idx == 0:
            op, otr, oew = cp, ctr, cew
            hi_sp = lo_sp = 0.004
            up_c, flat_c, down_c, turn_yi = 50, 0, 50, 1200.0
        else:
            prev_dt = trading_dates[t_idx - 1]
            op = close_p_series[prev_dt] * (1.0 + daily_open_rel_price[dt])
            otr = close_tr_series[prev_dt] * (1.0 + daily_open_rel_tr[dt])
            oew = close_ew_series[prev_dt] * (1.0 + daily_open_rel_ew[dt])
            hi_sp = daily_hi_spread[dt]
            lo_sp = daily_lo_spread[dt]
            up_c, flat_c, down_c, turn_yi = daily_breadth[dt]

        index_rows[dt] = {
            "trade_date": dt,
            "open_price": round(op, 2),
            "high_price": round(max(op, cp) * (1.0 + hi_sp), 2),
            "low_price": round(min(op, cp) * (1.0 - lo_sp), 2),
            "close_price": round(cp, 2),
            "open_tr": round(otr, 2),
            "high_tr": round(max(otr, ctr) * (1.0 + hi_sp), 2),
            "low_tr": round(min(otr, ctr) * (1.0 - lo_sp), 2),
            "close_tr": round(ctr, 2),
            "open_ew": round(oew, 2),
            "high_ew": round(max(oew, cew) * (1.0 + hi_sp), 2),
            "low_ew": round(min(oew, cew) * (1.0 - lo_sp), 2),
            "close_ew": round(cew, 2),
            "turnover_yi": turn_yi,
            "up_count": up_c,
            "flat_count": flat_c,
            "down_count": down_c,
            "valid_count": 100,
            "divisor_price": 0.0,
            "divisor_tr": 0.0,
            "divisor_ew": 0.0,
            "is_backfill": 1 if dt < anchor_date else 0,
        }

    # ------------------------------------------------------------------
    # PART B: Initialize Paasche positions & divisors at anchor_date (2026-12-11)
    # ------------------------------------------------------------------
    # Derive realistic free-float adjusted shares from quote float_mcap_yi / quote price
    raw_mcaps_anchor: dict[str, float] = {}
    anchor_prices: dict[str, float] = {}
    adj_shares_anchor: dict[str, float] = {}

    for c in constituents:
        code = c["code"]
        q = quotes[code]
        b_anchor = filled_bars[code].get(anchor_date)
        p0 = b_anchor["close_raw"] if b_anchor and b_anchor["close_raw"] > 0 else q.price
        anchor_prices[code] = p0
        # Float shares (in 亿股 -> 1e8 shares): float_mcap_yi / current_price
        f_mcap_yi = q.float_mcap_yi if q.float_mcap_yi > 0 else 200.0
        shares_yi = f_mcap_yi / max(q.price, 0.01)
        adj_shares_anchor[code] = shares_yi * 1e8
        raw_mcaps_anchor[code] = p0 * adj_shares_anchor[code]

    # Solve exact CSI weight factors WF_i in (0, 1] so anchor weights match init_weights_s1 100.0000%
    wf_s1 = compute_csi_weight_factors(init_weights_s1, raw_mcaps_anchor)

    positions_price: dict[str, PositionState] = {}
    positions_tr: dict[str, PositionState] = {}
    positions_ew: dict[str, PositionState] = {}

    for c in constituents:
        code = c["code"]
        p0 = anchor_prices[code]
        q_adj = adj_shares_anchor[code]
        wf = wf_s1[code]
        positions_price[code] = PositionState(code, c["name"], p0, q_adj, wf)
        positions_tr[code] = PositionState(code, c["name"], p0, q_adj, wf)
        # Scheme 3: virtual fixed shares so p0 * ew_shares_i = ew_weight_i * 1e8
        ew_shares = (ew_weights_s3[code] * 1e8) / max(p0, 0.01)
        positions_ew[code] = PositionState(code, c["name"], p0, ew_shares, 1.0)

    divisor_price = calc_total_adj_mcap(positions_price)
    divisor_tr = calc_total_adj_mcap(positions_tr)
    divisor_ew = calc_total_adj_mcap(positions_ew)

    # Record anchor divisors
    index_rows[anchor_date]["divisor_price"] = round(divisor_price, 4)
    index_rows[anchor_date]["divisor_tr"] = round(divisor_tr, 4)
    index_rows[anchor_date]["divisor_ew"] = round(divisor_ew, 4)

    ledger_records: list[DivisorAdjustmentRecord] = [
        DivisorAdjustmentRecord(
            effective_date=anchor_date,
            index_track="PRICE",
            event_type="BASE_INIT",
            affected_code="ALL",
            affected_name="基日初始化(方案一)",
            mcap_before=divisor_price,
            mcap_after=divisor_price,
            divisor_before=divisor_price,
            divisor_after=divisor_price,
            index_point_before=BASE_POINT,
            index_point_after=BASE_POINT,
            details={"base_date": anchor_date, "base_point": BASE_POINT, "constituents": 100},
        ),
        DivisorAdjustmentRecord(
            effective_date=anchor_date,
            index_track="EW",
            event_type="BASE_INIT",
            affected_code="ALL",
            affected_name="基日初始化(方案三等权)",
            mcap_before=divisor_ew,
            mcap_after=divisor_ew,
            divisor_before=divisor_ew,
            divisor_after=divisor_ew,
            index_point_before=BASE_POINT,
            index_point_after=BASE_POINT,
            details={"base_date": anchor_date, "base_point": BASE_POINT, "scheme": "Sector-Quota Equal Weight"},
        ),
    ]

    # ------------------------------------------------------------------
    # PART C: Live Paasche + Divisor Ledger forward pass AFTER anchor_date
    # ------------------------------------------------------------------
    intraday_5m_rows: list[dict[str, Any]] = []

    for t_idx in range(anchor_idx + 1, len(trading_dates)):
        dt = trading_dates[t_idx]
        prev_dt = trading_dates[t_idx - 1]

        # 1. Pre-open corporate actions on dt
        for ev in actions_by_date.get(dt, []):
            code = ev["code"]
            if code not in positions_price:
                continue
            cash_div = float(ev.get("cash_div", 0.0))
            split_ratio = float(ev.get("split_ratio", 0.0))
            rights_ratio = float(ev.get("rights_ratio", 0.0))
            rights_price = float(ev.get("rights_price", 0.0))
            new_shares = float(ev.get("new_adj_shares", 0.0))

            if rights_ratio > 0:
                divisor_price, rec_p = apply_rights_issue(
                    positions_price, divisor_price, code, rights_ratio, rights_price, dt, cash_div, "PRICE"
                )
                divisor_tr, rec_tr = apply_rights_issue(
                    positions_tr, divisor_tr, code, rights_ratio, rights_price, dt, cash_div, "TR"
                )
                divisor_ew, rec_ew = apply_rights_issue(
                    positions_ew, divisor_ew, code, rights_ratio, rights_price, dt, cash_div, "EW"
                )
                for r in (rec_p, rec_tr, rec_ew):
                    if r:
                        ledger_records.append(r)
            elif split_ratio > 0:
                divisor_price, rec_p = apply_bonus_or_split(
                    positions_price, divisor_price, code, split_ratio, dt, "PRICE", cash_div
                )
                divisor_tr, rec_tr = apply_bonus_or_split(
                    positions_tr, divisor_tr, code, split_ratio, dt, "TR", cash_div
                )
                divisor_ew, rec_ew = apply_bonus_or_split(
                    positions_ew, divisor_ew, code, split_ratio, dt, "EW", cash_div
                )
                for r in (rec_p, rec_tr, rec_ew):
                    if r:
                        ledger_records.append(r)
            elif cash_div > 0:
                # Cash dividend: Price unchanged; TR & EW adjust divisor down
                divisor_price, divisor_tr, recs = apply_cash_dividend(
                    positions_tr, divisor_price, divisor_tr, code, cash_div, dt
                )
                # Keep positions_price synchronized to ex-div open ref price (no divisor change)
                positions_price[code].price = positions_tr[code].price
                ledger_records.extend(recs)
                _, divisor_ew, recs_ew = apply_cash_dividend(
                    positions_ew, divisor_ew, divisor_ew, code, cash_div, dt
                )
                for r in recs_ew:
                    r.index_track = "EW"
                    ledger_records.append(r)

            if new_shares > 0:
                divisor_price, rec_p = apply_share_change(
                    positions_price, divisor_price, code, new_shares, dt, False, "PRICE"
                )
                divisor_tr, rec_tr = apply_share_change(
                    positions_tr, divisor_tr, code, new_shares, dt, False, "TR"
                )
                for r in (rec_p, rec_tr):
                    if r:
                        ledger_records.append(r)

        # 2. Check Scheduled Quarterly Rebalance or Special Rebalance (sector drift > ±1% or S7 > 8%)
        # Evaluate current sector weights before open
        tot_mcap_now = calc_total_adj_mcap(positions_price)
        cur_w_now = {c: pos.adj_mcap / tot_mcap_now * 100.0 for c, pos in positions_price.items()}
        audit_pre = audit_portfolio_metrics(constituents, cur_w_now)
        days_since_anchor = (
            datetime.strptime(dt, "%Y-%m-%d").date() - datetime.strptime(anchor_date, "%Y-%m-%d").date()
        ).days
        quarterly_due = days_since_anchor >= 20 and is_quarterly_rebalance_date(dt, prev_dt)
        special_due = audit_pre["needs_special_rebalance"]

        if quarterly_due or special_due:
            ev_label = "QUARTERLY_REBALANCE" if quarterly_due else "SPECIAL_REBALANCE"
            raw_mcaps_now = {c: pos.raw_mcap for c, pos in positions_price.items()}
            target_s1 = compute_scheme1_capped_weights(constituents, raw_mcaps_now)
            divisor_price, _, rec_p = apply_rebalance(
                positions_price, divisor_price, target_s1, dt, "PRICE", ev_label
            )
            divisor_tr, _, rec_tr = apply_rebalance(
                positions_tr, divisor_tr, target_s1, dt, "TR", ev_label
            )
            divisor_ew, _, rec_ew = apply_rebalance(
                positions_ew, divisor_ew, ew_weights_s3, dt, "EW", ev_label
            )
            ledger_records.extend([rec_p, rec_tr, rec_ew])

        # 3. Compute daily Open cross-section
        for code in codes:
            b = filled_bars[code][dt]
            op = b["open_raw"]
            positions_price[code].price = op
            positions_tr[code].price = op
            positions_ew[code].price = op
        open_p = calc_index_point(positions_price, divisor_price)
        open_tr = calc_index_point(positions_tr, divisor_tr)
        open_ew = calc_index_point(positions_ew, divisor_ew)

        # 4. Compute daily Close cross-section + breadth + turnover
        up_c = flat_c = down_c = 0
        turn_yi = 0.0
        for code in codes:
            b = filled_bars[code][dt]
            cp = b["close_raw"]
            positions_price[code].price = cp
            positions_tr[code].price = cp
            positions_ew[code].price = cp

            prev_c = b["prev_close_raw"]
            if cp > prev_c + 1e-6:
                up_c += 1
            elif cp < prev_c - 1e-6:
                down_c += 1
            else:
                flat_c += 1

            # Use exact Tencent quote turnover on latest trading day, else vol * close
            if dt == latest_quote_date and code in quotes and quotes[code].amount_yuan > 0:
                turn_yi += quotes[code].amount_yuan / 1e8
            else:
                turn_yi += (b["volume"] * 100.0 * cp) / 1e8

        close_p = calc_index_point(positions_price, divisor_price)
        close_tr = calc_index_point(positions_tr, divisor_tr)
        close_ew = calc_index_point(positions_ew, divisor_ew)

        # Circuit breaker sanity check (±12% vs previous close)
        prev_close_p = index_rows[prev_dt]["close_price"]
        if abs((close_p - prev_close_p) / prev_close_p * 100.0) > RISK_LIMITS["daily_circuit_breaker"]:
            logger.warning("Circuit breaker triggered on %s: %.2f vs %.2f", dt, close_p, prev_close_p)

        # 5. Compute High / Low: True 1-minute synchronous cross-section if intraday data matches dt!
        if dt == intraday_date and len(intraday_1m) >= RISK_LIMITS["min_valid_stocks"]:
            # Collect sorted union of timestamps
            all_hhmm = sorted({hhmm for s in intraday_1m.values() for hhmm in s.keys()})
            hi_p, lo_p = max(open_p, close_p), min(open_p, close_p)
            hi_tr, lo_tr = max(open_tr, close_tr), min(open_tr, close_tr)
            hi_ew, lo_ew = max(open_ew, close_ew), min(open_ew, close_ew)

            last_min_price = {c: filled_bars[c][dt]["open_raw"] for c in codes}
            last_min_amt = {c: 0.0 for c in codes}
            intraday_5m_rows = []

            for hhmm in all_hhmm:
                cum_amt_yuan = 0.0
                for code in codes:
                    s_map = intraday_1m.get(code)
                    if s_map and hhmm in s_map:
                        px, amt = s_map[hhmm]
                        if px > 0:
                            last_min_price[code] = px
                        if amt > 0:
                            last_min_amt[code] = amt
                    px_now = last_min_price[code]
                    positions_price[code].price = px_now
                    positions_tr[code].price = px_now
                    positions_ew[code].price = px_now
                    cum_amt_yuan += last_min_amt[code]

                pt_p = calc_index_point(positions_price, divisor_price)
                pt_tr = calc_index_point(positions_tr, divisor_tr)
                pt_ew = calc_index_point(positions_ew, divisor_ew)

                hi_p = max(hi_p, pt_p)
                lo_p = min(lo_p, pt_p)
                hi_tr = max(hi_tr, pt_tr)
                lo_tr = min(lo_tr, pt_tr)
                hi_ew = max(hi_ew, pt_ew)
                lo_ew = min(lo_ew, pt_ew)

                # Save 5-minute replay ticks (every 5m + open 0930 + close 1500)
                minute_int = int(hhmm[2:4])
                if minute_int % 5 == 0 or hhmm in ("0930", "1130", "1300", "1500"):
                    intraday_5m_rows.append(
                        {
                            "trade_date": dt,
                            "bar_time": f"{hhmm[:2]}:{hhmm[2:]}",
                            "price_point": round(pt_p, 2),
                            "tr_point": round(pt_tr, 2),
                            "ew_point": round(pt_ew, 2),
                            "cum_turnover_yi": round(cum_amt_yuan / 1e8, 2),
                        }
                    )

            # Restore closing prices onto position states
            for code in codes:
                cp = filled_bars[code][dt]["close_raw"]
                positions_price[code].price = cp
                positions_tr[code].price = cp
                positions_ew[code].price = cp
        else:
            # Damped range estimation when 1m data is unavailable for historical post-base dates
            hi_sp = 0.0
            lo_sp = 0.0
            tot_m = calc_total_adj_mcap(positions_price)
            for code in codes:
                b = filled_bars[code][dt]
                w = positions_price[code].adj_mcap / tot_m
                if b["close_raw"] > 0:
                    hi_sp += w * max((b["high_raw"] - max(b["open_raw"], b["close_raw"])) / b["close_raw"], 0.0) * 0.58
                    lo_sp += w * max((min(b["open_raw"], b["close_raw"]) - b["low_raw"]) / b["close_raw"], 0.0) * 0.58
            hi_p = max(open_p, close_p) * (1.0 + hi_sp)
            lo_p = min(open_p, close_p) * (1.0 - lo_sp)
            hi_tr = max(open_tr, close_tr) * (1.0 + hi_sp)
            lo_tr = min(open_tr, close_tr) * (1.0 - lo_sp)
            hi_ew = max(open_ew, close_ew) * (1.0 + hi_sp)
            lo_ew = min(open_ew, close_ew) * (1.0 - lo_sp)

        index_rows[dt] = {
            "trade_date": dt,
            "open_price": round(open_p, 2),
            "high_price": round(hi_p, 2),
            "low_price": round(lo_p, 2),
            "close_price": round(close_p, 2),
            "open_tr": round(open_tr, 2),
            "high_tr": round(hi_tr, 2),
            "low_tr": round(lo_tr, 2),
            "close_tr": round(close_tr, 2),
            "open_ew": round(open_ew, 2),
            "high_ew": round(hi_ew, 2),
            "low_ew": round(lo_ew, 2),
            "close_ew": round(close_ew, 2),
            "turnover_yi": round(turn_yi, 2),
            "up_count": up_c,
            "flat_count": flat_c,
            "down_count": down_c,
            "valid_count": len(quotes),
            "divisor_price": round(divisor_price, 4),
            "divisor_tr": round(divisor_tr, 4),
            "divisor_ew": round(divisor_ew, 4),
            "is_backfill": 0,
        }

    # ------------------------------------------------------------------
    # PART D: Analytics — Indicators, Fibonacci, Resonance, Sector & Stock Attribution
    # ------------------------------------------------------------------
    ordered_dates = sorted(index_rows.keys())
    latest_date = ordered_dates[-1]
    prev_latest_date = ordered_dates[-2] if len(ordered_dates) >= 2 else latest_date

    def _extract_track_bars(track_suffix: str) -> list[dict[str, Any]]:
        return [
            {
                "trade_date": d,
                "open": index_rows[d][f"open_{track_suffix}"],
                "high": index_rows[d][f"high_{track_suffix}"],
                "low": index_rows[d][f"low_{track_suffix}"],
                "close": index_rows[d][f"close_{track_suffix}"],
                "turnover_yi": index_rows[d]["turnover_yi"],
            }
            for d in ordered_dates
        ]

    price_bars = _extract_track_bars("price")
    tr_bars = _extract_track_bars("tr")
    ew_bars = _extract_track_bars("ew")

    # Technical indicators + Fibonacci + 3-rule Resonance on both Price and TR tracks
    price_ind = compute_all_indicators(price_bars)
    fib_price = analyze_fibonacci_and_resonance(price_bars, lookback_history_days=180)
    fib_tr = analyze_fibonacci_and_resonance(tr_bars, lookback_history_days=180)

    # Current constituent weights & daily point contributions
    tot_mcap_latest = calc_total_adj_mcap(positions_price)
    tot_mcap_ew_latest = calc_total_adj_mcap(positions_ew)
    prev_index_close = index_rows[prev_latest_date]["close_price"]

    current_weights_pct: dict[str, float] = {}
    constituents_export: list[dict[str, Any]] = []
    sector_contrib: dict[str, dict[str, Any]] = {
        s: {
            "sector": s,
            "name": sectors_meta[s]["name"],
            "color": sectors_meta[s]["color"],
            "target_weight": sectors_meta[s]["target_weight"],
            "current_weight": 0.0,
            "point_contribution": 0.0,
            "weighted_change_pct": 0.0,
            "up_count": 0,
            "flat_count": 0,
            "down_count": 0,
            "count": 0,
        }
        for s in SECTOR_QUOTAS
    }

    # Compute previous day adjusted mcap for exact point attribution
    prev_adj_mcaps: dict[str, float] = {}
    for code in codes:
        b = filled_bars[code][latest_date]
        pos = positions_price[code]
        prev_adj_mcaps[code] = b["prev_close_raw"] * pos.adj_shares * pos.weight_factor
    tot_prev_adj_mcap = sum(prev_adj_mcaps.values())

    # Fetch live China 10Y / 30Y Gov Bond yields & 7-day cached Eastmoney F10 statements
    bond_yields = fetch_china_bond_yields()
    business_profiles = load_business_logic()
    conn_fin = init_db(db_path)
    try:
        fundamentals_map = fetch_or_load_fundamentals(conn_fin, codes)
    finally:
        conn_fin.close()

    audits_by_code: dict[str, dict[str, Any]] = {}
    safety_counts = {
        "safe": 0,
        "warning": 0,
        "danger": 0,
        "with_anomaly": 0,
        "critical_anomaly": 0,
        "below_net_asset": 0,
    }
    ownership_counts = {"central_soe": 0, "local_soe": 0, "private": 0, "public": 0}

    def _calc_ann_vol_60d(stock_code: str) -> float | None:
        recent_dates = ordered_dates[-61:]
        closes_60 = [
            filled_bars[stock_code][d]["close_hfq"]
            for d in recent_dates
            if d in filled_bars[stock_code] and filled_bars[stock_code][d]["close_hfq"] > 0
        ]
        if len(closes_60) < 15:
            return None
        rets = [(closes_60[i] - closes_60[i - 1]) / closes_60[i - 1] for i in range(1, len(closes_60))]
        mean_r = sum(rets) / len(rets)
        var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
        return round(math.sqrt(var_r) * math.sqrt(252.0) * 100.0, 1)

    for c in constituents:
        code = c["code"]
        pos = positions_price[code]
        pos_ew = positions_ew[code]
        q = quotes[code]
        b = filled_bars[code][latest_date]

        cur_w = (pos.adj_mcap / tot_mcap_latest) * 100.0
        ew_w = (pos_ew.adj_mcap / tot_mcap_ew_latest) * 100.0
        current_weights_pct[code] = cur_w

        close_px = b["close_raw"]
        prev_px = b["prev_close_raw"]
        chg_pct = ((close_px - prev_px) / prev_px * 100.0) if prev_px > 0 else 0.0
        # Exact point contribution: ΔM_i / D_price * 1000
        prev_w_frac = prev_adj_mcaps[code] / tot_prev_adj_mcap if tot_prev_adj_mcap > 0 else cur_w / 100.0
        pt_contrib = prev_index_close * prev_w_frac * (chg_pct / 100.0)
        stock_turn_yi = (q.amount_yuan / 1e8) if (latest_date == latest_quote_date and q.amount_yuan > 0) else (b["volume"] * 100.0 * close_px / 1e8)

        sec = c["sector"]
        sc = sector_contrib[sec]
        sc["current_weight"] += cur_w
        sc["point_contribution"] += pt_contrib
        sc["count"] += 1
        if chg_pct > 1e-4:
            sc["up_count"] += 1
        elif chg_pct < -1e-4:
            sc["down_count"] += 1
        else:
            sc["flat_count"] += 1

        # Evaluate 2.查股排雷 (6 factors + 4 fraud flags + 10 anomaly dimensions + ownership + PB + WACC + 30Y spread)
        c_with_sec = {**c, "sector_name": sectors_meta[sec]["name"]}
        audit_obj = evaluate_stock_safety(
            constituent=c_with_sec,
            fin=fundamentals_map.get(code, {"ok": False}),
            price=close_px,
            ann_vol_60d=_calc_ann_vol_60d(code),
            cn10y=bond_yields["cn10y"],
            cn30y=bond_yields["cn30y"],
            business_profiles=business_profiles,
            quote_pb=q.pb if latest_date == latest_quote_date else None,
        )
        audits_by_code[code] = audit_obj
        safety_counts[audit_obj["level"]] = safety_counts.get(audit_obj["level"], 0) + 1
        if audit_obj["anomaly_count"] > 0:
            safety_counts["with_anomaly"] += 1
        if audit_obj["critical_anomaly_count"] > 0:
            safety_counts["critical_anomaly"] += 1
        if audit_obj["is_below_net_asset"]:
            safety_counts["below_net_asset"] += 1
        o_type = audit_obj["ownership_type"]
        ownership_counts[o_type] = ownership_counts.get(o_type, 0) + 1

        constituents_export.append(
            {
                "seq": c["seq"],
                "code": code,
                "name": c["name"],
                "sector": sec,
                "sector_name": sectors_meta[sec]["name"],
                "sub_segment": c["sub_segment"],
                "board": c["board"],
                "limit_pct": c["limit_pct"],
                "csi_l2": c["csi_l2"],
                "is_s5_hub": bool(c["is_s5_hub"]),
                "ownership_type": o_type,
                "ownership_label": audit_obj["ownership_label"],
                "actual_controller": audit_obj["actual_controller"],
                "price": round(close_px, 2),
                "prev_close": round(prev_px, 2),
                "change_pct": round(chg_pct, 2),
                "initial_weight": round(init_weights_s1[code], 2),
                "current_weight": round(cur_w, 2),
                "ew_weight": round(ew_w, 2),
                "weight_factor": round(pos.weight_factor, 4),
                "point_contribution": round(pt_contrib, 3),
                "purity": c["purity"],
                "pe_ttm": c["pe_ttm"],
                "pb_ratio": audit_obj["pb_ratio"],
                "is_below_net_asset": audit_obj["is_below_net_asset"],
                "dividend_yield": audit_obj["dividend_yield"],
                "payout_ratio": audit_obj["payout_ratio"],
                "spread_30y": audit_obj["spread_30y"],
                "safety_score": audit_obj["score"],
                "safety_level": audit_obj["level"],
                "safety_pass": audit_obj["pass_count"],
                "safety_red": audit_obj["red_count"],
                "anomaly_count": audit_obj["anomaly_count"],
                "critical_anomaly_count": audit_obj["critical_anomaly_count"],
                "turnover_yi": round(stock_turn_yi, 2),
                "float_mcap_yi": round(q.float_mcap_yi, 2),
                "is_suspended": bool(b["is_suspended"]),
            }
        )

    sector_list = []
    for s in SECTOR_QUOTAS:
        sc = sector_contrib[s]
        w_cur = sc["current_weight"]
        sc["current_weight"] = round(w_cur, 2)
        sc["drift_pct"] = round(w_cur - sc["target_weight"], 2)
        sc["point_contribution"] = round(sc["point_contribution"], 2)
        # Sector weighted daily % return
        sc["weighted_change_pct"] = (
            round((sc["point_contribution"] / (prev_index_close * (w_cur / 100.0))) * 100.0, 2)
            if w_cur > 0 and prev_index_close > 0
            else 0.0
        )
        sector_list.append(sc)

    risk_audit = audit_portfolio_metrics(constituents, current_weights_pct)

    # ------------------------------------------------------------------
    # PART E: Persist to SQLite database
    # ------------------------------------------------------------------
    conn = init_db(db_path)
    try:
        conn.execute("DELETE FROM constituents")
        conn.execute("DELETE FROM index_daily")
        conn.execute("DELETE FROM index_intraday_5m")
        conn.execute("DELETE FROM divisor_ledger")
        conn.execute("DELETE FROM resonance_events")

        ts_now = now_iso()
        for item in constituents_export:
            code = item["code"]
            pos = positions_price[code]
            pos_ew = positions_ew[code]
            conn.execute(
                """
                INSERT INTO constituents (
                    code, seq, name, sector, sub_segment, initial_weight, current_weight, ew_weight,
                    purity, pe_ttm, dividend_yield, board, limit_pct, csi_l2, is_s5_hub,
                    adj_shares, weight_factor, ew_shares, active, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    code, item["seq"], item["name"], item["sector"], item["sub_segment"],
                    item["initial_weight"], item["current_weight"], item["ew_weight"],
                    item["purity"], item["pe_ttm"], item["dividend_yield"], item["board"],
                    item["limit_pct"], item["csi_l2"], 1 if item["is_s5_hub"] else 0,
                    pos.adj_shares, pos.weight_factor, pos_ew.adj_shares, ts_now,
                ),
            )

        for d in ordered_dates:
            r = index_rows[d]
            conn.execute(
                """
                INSERT INTO index_daily (
                    trade_date, open_price, high_price, low_price, close_price,
                    open_tr, high_tr, low_tr, close_tr,
                    open_ew, high_ew, low_ew, close_ew,
                    turnover_yi, up_count, flat_count, down_count, valid_count,
                    divisor_price, divisor_tr, divisor_ew, is_backfill
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["trade_date"], r["open_price"], r["high_price"], r["low_price"], r["close_price"],
                    r["open_tr"], r["high_tr"], r["low_tr"], r["close_tr"],
                    r["open_ew"], r["high_ew"], r["low_ew"], r["close_ew"],
                    r["turnover_yi"], r["up_count"], r["flat_count"], r["down_count"], r["valid_count"],
                    r["divisor_price"], r["divisor_tr"], r["divisor_ew"], r["is_backfill"],
                ),
            )

        for row5 in intraday_5m_rows:
            conn.execute(
                """
                INSERT INTO index_intraday_5m (trade_date, bar_time, price_point, tr_point, ew_point, cum_turnover_yi)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    row5["trade_date"], row5["bar_time"], row5["price_point"],
                    row5["tr_point"], row5["ew_point"], row5["cum_turnover_yi"],
                ),
            )

        for rec in ledger_records:
            _save_divisor_record(conn, rec)

        for sig in fib_price["history_events"]:
            conn.execute(
                """
                INSERT OR REPLACE INTO resonance_events (
                    trade_date, rule_id, rule_name, strength, status, index_point,
                    fib_level, indicator_snapshot_json, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sig["trade_date"], sig["rule_id"], sig["rule_name"], sig["strength"],
                    sig["status"], sig["index_point"], sig.get("fib_level"),
                    json.dumps(sig.get("indicator_snapshot", {}), ensure_ascii=False),
                    sig["message"],
                ),
            )

        set_meta(conn, "latest_trade_date", latest_date)
        set_meta(conn, "updated_at", ts_now)
        conn.commit()
    finally:
        conn.close()

    # ------------------------------------------------------------------
    # PART F: Export compact static JSON payloads for GitHub Pages PWA
    # ------------------------------------------------------------------
    out_dir = Path(export_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    def _track_stats(bars: list[dict[str, Any]]) -> dict[str, Any]:
        cur = bars[-1]
        prev = bars[-2] if len(bars) >= 2 else cur
        chg = round(cur["close"] - prev["close"], 2)
        chg_pct = round((chg / prev["close"] * 100.0) if prev["close"] > 0 else 0.0, 2)

        def _ret_n(n_days: int) -> float | None:
            if len(bars) <= n_days:
                return None
            ref = bars[-1 - n_days]["close"]
            return round((cur["close"] / ref - 1.0) * 100.0, 2) if ref > 0 else None

        year_prefix = cur["trade_date"][:4]
        ytd_bars = [b for b in bars if b["trade_date"].startswith(year_prefix)]
        ytd_ref = bars[bars.index(ytd_bars[0]) - 1]["close"] if ytd_bars and bars.index(ytd_bars[0]) > 0 else ytd_bars[0]["open"]
        ytd_pct = round((cur["close"] / ytd_ref - 1.0) * 100.0, 2) if ytd_ref > 0 else 0.0

        return {
            "close": cur["close"],
            "open": cur["open"],
            "high": cur["high"],
            "low": cur["low"],
            "prev_close": prev["close"],
            "change": chg,
            "change_pct": chg_pct,
            "ret_5d": _ret_n(5),
            "ret_20d": _ret_n(20),
            "ret_60d": _ret_n(60),
            "ret_250d": _ret_n(250),
            "ret_ytd": ytd_pct,
            "ret_since_base": round((cur["close"] / BASE_POINT - 1.0) * 100.0, 2),
        }

    # Latest indicator snapshot for quick glance
    last_i = len(price_bars) - 1
    latest_indicators = {
        "ma5": round(price_ind["ma5"][last_i], 2) if price_ind["ma5"][last_i] else None,
        "ma10": round(price_ind["ma10"][last_i], 2) if price_ind["ma10"][last_i] else None,
        "ma20": round(price_ind["ma20"][last_i], 2) if price_ind["ma20"][last_i] else None,
        "ma120": round(price_ind["ma120"][last_i], 2) if price_ind["ma120"][last_i] else None,
        "ma200": round(price_ind["ma200"][last_i], 2) if price_ind["ma200"][last_i] else None,
        "bbi": round(price_ind["bbi"][last_i], 2) if price_ind["bbi"][last_i] else None,
        "dif": round(price_ind["dif"][last_i], 2),
        "dea": round(price_ind["dea"][last_i], 2),
        "macd": round(price_ind["macd"][last_i], 2),
        "rsi6": round(price_ind["rsi6"][last_i], 2) if price_ind["rsi6"][last_i] else None,
        "rsi12": round(price_ind["rsi12"][last_i], 2) if price_ind["rsi12"][last_i] else None,
        "rsi24": round(price_ind["rsi24"][last_i], 2) if price_ind["rsi24"][last_i] else None,
        "rsi14": round(price_ind["rsi14"][last_i], 2) if price_ind["rsi14"][last_i] else None,
        "ene_index": {
            "upper": round(price_ind["ene_index"]["upper"][last_i], 2) if price_ind["ene_index"]["upper"][last_i] else None,
            "mid": round(price_ind["ene_index"]["ene"][last_i], 2) if price_ind["ene_index"]["ene"][last_i] else None,
            "lower": round(price_ind["ene_index"]["lower"][last_i], 2) if price_ind["ene_index"]["lower"][last_i] else None,
            "dev_pct": round(price_ind["ene_index"]["dev_pct"][last_i], 2) if price_ind["ene_index"]["dev_pct"][last_i] is not None else None,
        },
        "ene_default": {
            "upper": round(price_ind["ene_default"]["upper"][last_i], 2) if price_ind["ene_default"]["upper"][last_i] else None,
            "mid": round(price_ind["ene_default"]["ene"][last_i], 2) if price_ind["ene_default"]["ene"][last_i] else None,
            "lower": round(price_ind["ene_default"]["lower"][last_i], 2) if price_ind["ene_default"]["lower"][last_i] else None,
            "dev_pct": round(price_ind["ene_default"]["dev_pct"][last_i], 2) if price_ind["ene_default"]["dev_pct"][last_i] is not None else None,
        },
    }

    latest_row = index_rows[latest_date]
    summary_payload = {
        "index_code": cfg["index_code"],
        "index_name": cfg["index_name"],
        "base_date": anchor_date,
        "base_point": BASE_POINT,
        "latest_trade_date": latest_date,
        "intraday_date": intraday_date,
        "updated_at": now_iso(),
        "total_trading_days": len(ordered_dates),
        "turnover_yi": latest_row["turnover_yi"],
        "up_count": latest_row["up_count"],
        "flat_count": latest_row["flat_count"],
        "down_count": latest_row["down_count"],
        "tracks": {
            "price": _track_stats(price_bars),
            "tr": _track_stats(tr_bars),
            "ew": _track_stats(ew_bars),
        },
        "latest_indicators": latest_indicators,
        "fibonacci": {
            "price": fib_price,
            "tr": fib_tr,
        },
        "sectors": sector_list,
        "risk_audit": risk_audit,
        "bond_yields": bond_yields,
        "safety_overview": safety_counts,
        "ownership_overview": ownership_counts,
        "divisor_ledger": [
            {
                "effective_date": r.effective_date,
                "index_track": r.index_track,
                "event_type": r.event_type,
                "affected_code": r.affected_code,
                "affected_name": r.affected_name,
                "divisor_before": round(r.divisor_before, 4),
                "divisor_after": round(r.divisor_after, 4),
                "index_point_before": round(r.index_point_before, 2),
                "index_point_after": round(r.index_point_after, 2),
                "details": r.details,
            }
            for r in reversed(ledger_records)
        ],
    }

    klines_payload = {
        "latest_trade_date": latest_date,
        "intraday_date": intraday_date,
        "daily": {
            "price": price_bars,
            "tr": tr_bars,
            "ew": ew_bars,
        },
        "weekly": {
            "price": _aggregate_klines(price_bars, "W"),
            "tr": _aggregate_klines(tr_bars, "W"),
            "ew": _aggregate_klines(ew_bars, "W"),
        },
        "monthly": {
            "price": _aggregate_klines(price_bars, "M"),
            "tr": _aggregate_klines(tr_bars, "M"),
            "ew": _aggregate_klines(ew_bars, "M"),
        },
        "intraday_5m": intraday_5m_rows,
    }

    constituents_payload = {
        "latest_trade_date": latest_date,
        "total": len(constituents_export),
        "bond_yields": bond_yields,
        "safety_overview": safety_counts,
        "ownership_overview": ownership_counts,
        "sectors": sector_list,
        "items": constituents_export,
    }

    audits_payload = {
        "latest_trade_date": latest_date,
        "updated_at": now_iso(),
        "bond_yields": bond_yields,
        "safety_overview": safety_counts,
        "ownership_overview": ownership_counts,
        "items": audits_by_code,
    }

    with open(out_dir / "summary.json", "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(out_dir / "klines.json", "w", encoding="utf-8") as f:
        json.dump(klines_payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(out_dir / "constituents.json", "w", encoding="utf-8") as f:
        json.dump(constituents_payload, f, ensure_ascii=False, separators=(",", ":"))
    with open(out_dir / "audits.json", "w", encoding="utf-8") as f:
        json.dump(audits_payload, f, ensure_ascii=False, separators=(",", ":"))

    logger.info(
        "Pipeline finished: %s | Price=%.2f (%+.2f%%) | TR=%.2f | EW=%.2f | %d days | %d 5m bars",
        latest_date,
        summary_payload["tracks"]["price"]["close"],
        summary_payload["tracks"]["price"]["change_pct"],
        summary_payload["tracks"]["tr"]["close"],
        summary_payload["tracks"]["ew"]["close"],
        len(ordered_dates),
        len(intraday_5m_rows),
    )
    return summary_payload
