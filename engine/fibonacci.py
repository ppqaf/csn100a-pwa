"""ATR-Adaptive ZigZag Auto Fibonacci Retracement & 3-Rule Resonance Engine (Section 6).

Implements:
- Auto Fib Retracement with Depth=10 (5 bars left/right pivot check) and Deviation = max(3 * ATR(10)/Close, 0.08).
- Automatic direction flip: Uptrend (P_L before P_H -> support L_r) vs Downtrend (P_H before P_L -> resistance R_r).
- Five-level Chinese semantic system (23.6%, 38.2%, 50.0%, 61.8%, 78.6% + 0.0%/100.0%).
- Three quantified combo resonance rules:
  * Rule 1: 61.8% Retracement + MA200 Strong Support
  * Rule 2: 38.2% Retracement + MACD Golden Cross Rebound
  * Rule 3: 78.6% Deep Retracement + RSI Oversold (with 2-day close < L_786 * 0.99 Reversal Alert override)
- 8% narrow-range mute gate (震荡市静音闸门) to prevent noisy false signals.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .indicators import compute_all_indicators

FIB_SEMANTICS: list[dict[str, Any]] = [
    {
        "ratio": 0.0,
        "label": "0.0%",
        "name": "波段极值点",
        "color": "#94A3B8",
        "dashed": True,
        "tip": "波段极值点（突破即创阶段新高/新低）",
    },
    {
        "ratio": 0.236,
        "label": "23.6%",
        "name": "轻度回撤",
        "color": "#38BDF8",
        "dashed": False,
        "tip": "轻度回撤：表明市场较为强势，强势主趋势常见浅幅整理位",
    },
    {
        "ratio": 0.382,
        "label": "38.2%",
        "name": "常见回撤位",
        "color": "#3B82F6",
        "dashed": False,
        "tip": "常见回撤位：趋势可能继续，企稳时重点关注 MACD 金叉共振",
    },
    {
        "ratio": 0.5,
        "label": "50.0%",
        "name": "心理中枢位",
        "color": "#94A3B8",
        "dashed": False,
        "tip": "心理支撑/阻力位：非严格斐波那契数值，但市场普遍认可的半幅中枢",
    },
    {
        "ratio": 0.618,
        "label": "61.8%",
        "name": "黄金分割位",
        "color": "#F59E0B",
        "dashed": False,
        "tip": "黄金分割位：强支撑或强阻力区，重点关注与 MA200 年线交汇共振",
    },
    {
        "ratio": 0.786,
        "label": "78.6%",
        "name": "深度回撤位",
        "color": "#F97316",
        "dashed": False,
        "tip": "深度回撤位：可结合 RSI 超卖观察低吸窗口；若有效失守则可能趋势反转",
    },
    {
        "ratio": 1.0,
        "label": "100.0%",
        "name": "波段起点原点",
        "color": "#64748B",
        "dashed": True,
        "tip": "波段起点原点（跌破/突破说明原主导波段失效，须重绘更大级别波段）",
    },
]


@dataclass
class Pivot:
    index: int
    trade_date: str
    price: float
    kind: str  # "HIGH" | "LOW"


def detect_zigzag_pivots(
    bars: list[dict[str, Any]],
    atr10: list[float | None],
    depth: int = 10,
    min_swing_pct: float = 0.08,
    atr_mult: float = 3.0,
) -> list[Pivot]:
    """ATR-adaptive ZigZag pivot extraction (TradingView Auto Fib core logic)."""
    n = len(bars)
    half = max(depth // 2, 2)
    if n < depth + 1:
        return []

    raw_pivots: list[Pivot] = []
    for i in range(half, n - half):
        hi = float(bars[i]["high"])
        lo = float(bars[i]["low"])
        window_hi = max(float(bars[j]["high"]) for j in range(i - half, i + half + 1))
        window_lo = min(float(bars[j]["low"]) for j in range(i - half, i + half + 1))
        is_hi = hi >= window_hi
        is_lo = lo <= window_lo
        if is_hi and not is_lo:
            raw_pivots.append(Pivot(i, str(bars[i]["trade_date"]), hi, "HIGH"))
        elif is_lo and not is_hi:
            raw_pivots.append(Pivot(i, str(bars[i]["trade_date"]), lo, "LOW"))
        elif is_hi and is_lo:
            # Disambiguate outside bar by close direction
            kind = "HIGH" if float(bars[i]["close"]) >= float(bars[i]["open"]) else "LOW"
            raw_pivots.append(Pivot(i, str(bars[i]["trade_date"]), hi if kind == "HIGH" else lo, kind))

    if not raw_pivots:
        return []

    # Alternate highs/lows and enforce ATR-adaptive reversal threshold
    pivots: list[Pivot] = [raw_pivots[0]]
    for cand in raw_pivots[1:]:
        last = pivots[-1]
        if cand.kind == last.kind:
            if (cand.kind == "HIGH" and cand.price > last.price) or (
                cand.kind == "LOW" and cand.price < last.price
            ):
                pivots[-1] = cand
            continue

        close_c = max(float(bars[cand.index]["close"]), 1e-6)
        atr_val = atr10[cand.index] if cand.index < len(atr10) and atr10[cand.index] is not None else 0.0
        dev_threshold = max(min_swing_pct, (atr_mult * float(atr_val) / close_c))
        move_pct = abs(cand.price - last.price) / max(min(cand.price, last.price), 1e-6)
        if move_pct >= dev_threshold:
            pivots.append(cand)

    return pivots


def extract_active_swing(
    bars: list[dict[str, Any]],
    atr10: list[float | None],
    depth: int = 10,
    min_swing_pct: float = 0.08,
) -> dict[str, Any]:
    """Extract the most recent confirmed swing (or fallback range if in narrow consolidation)."""
    n = len(bars)
    if n < 2:
        return {"valid": False, "is_narrow_range": True, "amplitude_pct": 0.0, "levels": []}

    pivots = detect_zigzag_pivots(bars, atr10, depth=depth, min_swing_pct=min_swing_pct)

    # Select the most recent confirmed major leg; if none meets >= 8%, use recent 120-bar range to measure amplitude
    if len(pivots) >= 2:
        p1, p2 = pivots[-2], pivots[-1]
    else:
        lookback = bars[max(0, n - 120) :]
        offset = max(0, n - 120)
        hi_idx = max(range(len(lookback)), key=lambda k: float(lookback[k]["high"]))
        lo_idx = min(range(len(lookback)), key=lambda k: float(lookback[k]["low"]))
        hi_p = Pivot(offset + hi_idx, str(lookback[hi_idx]["trade_date"]), float(lookback[hi_idx]["high"]), "HIGH")
        lo_p = Pivot(offset + lo_idx, str(lookback[lo_idx]["trade_date"]), float(lookback[lo_idx]["low"]), "LOW")
        p1, p2 = (lo_p, hi_p) if lo_p.index < hi_p.index else (hi_p, lo_p)

    direction = "UP" if p1.kind == "LOW" and p2.kind == "HIGH" else "DOWN"
    p_low = min(p1.price, p2.price)
    p_high = max(p1.price, p2.price)
    amp_pct = ((p_high - p_low) / p_low * 100.0) if p_low > 0 else 0.0
    is_narrow_range = amp_pct < (min_swing_pct * 100.0)

    latest_close = float(bars[-1]["close"])
    levels: list[dict[str, Any]] = []
    span = p_high - p_low

    for spec in FIB_SEMANTICS:
        r = spec["ratio"]
        if direction == "UP":
            price = p_high - r * span
        else:
            price = p_low + r * span
        dist_pct = ((latest_close - price) / price * 100.0) if price > 0 else 0.0
        levels.append(
            {
                "ratio": r,
                "label": spec["label"],
                "name": spec["name"],
                "price": round(price, 2),
                "distance_pct": round(dist_pct, 2),
                "color": spec["color"],
                "dashed": spec["dashed"],
                "tip": spec["tip"],
            }
        )

    return {
        "valid": True,
        "direction": direction,
        "direction_label": "上涨回撤支撑" if direction == "UP" else "下跌反弹阻力",
        "start_index": p1.index,
        "start_date": p1.trade_date,
        "start_price": round(p1.price, 2),
        "end_index": p2.index,
        "end_date": p2.trade_date,
        "end_price": round(p2.price, 2),
        "p_low": round(p_low, 2),
        "p_high": round(p_high, 2),
        "amplitude_pct": round(amp_pct, 2),
        "is_narrow_range": is_narrow_range,
        "levels": levels,
    }


def evaluate_resonance_at_index(
    bars: list[dict[str, Any]],
    ind: dict[str, Any],
    idx: int,
    swing: dict[str, Any],
    rsi_mode: str = "RSI14",
) -> dict[str, Any]:
    """Evaluate all 3 quantified resonance rules at bar `idx` (Section 6.2 & 6.3)."""
    bar = bars[idx]
    close_p = float(bar["close"])
    low_p = float(bar["low"])
    open_p = float(bar["open"])
    high_p = float(bar["high"])
    trade_date = str(bar["trade_date"])

    if not swing.get("valid") or swing.get("is_narrow_range"):
        return {
            "trade_date": trade_date,
            "muted": True,
            "mute_reason": "当前为窄幅震荡区（最近有效波段振幅不足8%），自动共振预警已暂停",
            "signals": [],
            "rules_status": _empty_rules_status(muted=True),
        }

    is_uptrend = swing["direction"] == "UP" and swing["amplitude_pct"] >= 8.0
    level_map = {lv["label"]: lv["price"] for lv in swing["levels"]}
    l382 = level_map["38.2%"]
    l500 = level_map["50.0%"]
    l618 = level_map["61.8%"]
    l786 = level_map["78.6%"]
    p_low = swing["p_low"]

    ma200 = ind["ma200"][idx]
    dif = ind["dif"][idx]
    dea = ind["dea"][idx]
    macd_bar = ind["macd"][idx]
    rsi14 = ind["rsi14"][idx]
    rsi6 = ind["rsi6"][idx]
    rsi12 = ind["rsi12"][idx]

    signals: list[dict[str, Any]] = []
    rules_status: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # Rule 1: 61.8% Retracement + MA200 Strong Support
    # ------------------------------------------------------------------
    r1_triggered = False
    r1_strength = "未触发"
    r1_detail = ""
    if is_uptrend and ma200 is not None and ma200 > 0:
        space_gap_pct = abs(l618 - ma200) / ma200 * 100.0
        center = (l618 + ma200) / 2.0
        in_zone = (abs(low_p - center) / center <= 0.01) or (abs(close_p - center) / center <= 0.01)
        not_broken = close_p >= l618 * 0.99
        if space_gap_pct <= 1.5 and in_zone and not_broken:
            r1_triggered = True
            # Check long lower shadow or shrinking turnover for "强共振"
            body = max(abs(close_p - open_p), 1e-6)
            lower_shadow = min(open_p, close_p) - low_p
            prev_turn = float(bars[idx - 1].get("turnover_yi", 0.0)) if idx > 0 else 0.0
            cur_turn = float(bar.get("turnover_yi", 0.0))
            is_strong = (lower_shadow >= body * 1.2) or (prev_turn > 0 and cur_turn < prev_turn * 0.85)
            r1_strength = "强共振" if is_strong else "标准共振"
            msg = (
                f"【黄金强支撑共振】六张网100指数回踩61.8%黄金分割位（{l618:.2f}）与"
                f"200日年线（{ma200:.2f}）重合区，{r1_strength}成立，建议密切观察企稳承接信号。"
            )
            signals.append(
                {
                    "trade_date": trade_date,
                    "rule_id": "R1_FIB618_MA200",
                    "rule_name": "61.8% + MA200 强支撑",
                    "strength": r1_strength,
                    "status": "CONFIRMED",
                    "severity": "bullish",
                    "index_point": round(close_p, 2),
                    "fib_level": l618,
                    "indicator_snapshot": {"ma200": round(ma200, 2), "gap_pct": round(space_gap_pct, 2)},
                    "message": msg,
                }
            )
            r1_detail = f"重合偏差 {space_gap_pct:.2f}%，已触达中枢 {center:.2f}"
        else:
            r1_detail = f"61.8%={l618:.2f} / MA200={ma200:.2f}（间距 {space_gap_pct:.2f}%）"
    else:
        r1_detail = "需上涨波段(≥8%)且MA200就绪"

    rules_status.append(
        {
            "rule_id": "R1_FIB618_MA200",
            "title": "强支撑区域",
            "formula": "61.8%回撤位 + MA200年线",
            "triggered": r1_triggered,
            "strength": r1_strength,
            "severity": "bullish" if r1_triggered else "neutral",
            "detail": r1_detail,
        }
    )

    # ------------------------------------------------------------------
    # Rule 2: 38.2% Retracement + MACD Golden Cross Rebound
    # ------------------------------------------------------------------
    r2_triggered = False
    r2_strength = "未触发"
    r2_detail = ""
    if is_uptrend and idx >= 1:
        # Check if low within last 5 trading days touched L382 ±1.0% and no close broke below L500
        start_w = max(0, idx - 4)
        touched_days = [
            j
            for j in range(start_w, idx + 1)
            if abs(float(bars[j]["low"]) - l382) / l382 <= 0.01
            or (float(bars[j]["low"]) <= l382 * 1.01 and float(bars[j]["close"]) >= l382 * 0.99)
        ]
        never_broke_50 = all(float(bars[j]["close"]) >= l500 for j in range(start_w, idx + 1))

        # Standard golden cross today: DIF_{t-1} <= DEA_{t-1} and DIF_t > DEA_t and MACD > 0
        golden_cross = (
            ind["dif"][idx - 1] <= ind["dea"][idx - 1]
            and dif > dea
            and macd_bar > 0
        )
        # Touch occurred today or within 0..3 trading days before golden cross
        valid_touch = any(0 <= (idx - j) <= 3 for j in touched_days)

        if valid_touch and never_broke_50 and golden_cross:
            r2_triggered = True
            r2_strength = "强反弹" if (dif > 0 and dea > 0) else "标准反弹"
            msg = (
                f"【顺势反弹共振】指数在38.2%常见回撤位（{l382:.2f}）获支撑，"
                f"且日线MACD触发金叉（DIF={dif:.2f}上穿DEA={dea:.2f}），原上升趋势延续概率提升。"
            )
            signals.append(
                {
                    "trade_date": trade_date,
                    "rule_id": "R2_FIB382_MACD",
                    "rule_name": "38.2% + MACD金叉",
                    "strength": r2_strength,
                    "status": "CONFIRMED",
                    "severity": "bullish",
                    "index_point": round(close_p, 2),
                    "fib_level": l382,
                    "indicator_snapshot": {"dif": round(dif, 2), "dea": round(dea, 2), "macd": round(macd_bar, 2)},
                    "message": msg,
                }
            )
            r2_detail = f"38.2%={l382:.2f}企稳 + MACD金叉"
        else:
            dist382 = (close_p - l382) / l382 * 100.0
            r2_detail = f"距38.2%({l382:.2f}) {dist382:+.2f}% · MACD柱 {macd_bar:+.2f}"
    else:
        r2_detail = "需上涨波段回调结构"

    rules_status.append(
        {
            "rule_id": "R2_FIB382_MACD",
            "title": "可能反弹信号",
            "formula": "38.2%回撤位 + MACD金叉",
            "triggered": r2_triggered,
            "strength": r2_strength,
            "severity": "bullish" if r2_triggered else "neutral",
            "detail": r2_detail,
        }
    )

    # ------------------------------------------------------------------
    # Rule 3: 78.6% Deep Retracement + RSI Oversold (or 2-Day Reversal Alert)
    # ------------------------------------------------------------------
    r3_triggered = False
    r3_strength = "未触发"
    r3_severity = "neutral"
    r3_detail = ""

    if is_uptrend:
        # Reversal circuit breaker: 2 consecutive closes < L786 * 0.99
        two_day_breakdown = (
            idx >= 1
            and close_p < l786 * 0.99
            and float(bars[idx - 1]["close"]) < l786 * 0.99
        )
        if two_day_breakdown:
            r3_triggered = True
            r3_strength = "趋势反转警戒"
            r3_severity = "danger"
            msg = (
                f"【趋势反转警戒】指数已连续2个交易日收盘有效失守78.6%深度回撤位（{l786:.2f}），"
                f"已自动撤销低吸提示，须严防主导趋势反转风险。"
            )
            signals.append(
                {
                    "trade_date": trade_date,
                    "rule_id": "R3_FIB786_REVERSAL",
                    "rule_name": "78.6% 失守反转警戒",
                    "strength": r3_strength,
                    "status": "CONFIRMED",
                    "severity": "danger",
                    "index_point": round(close_p, 2),
                    "fib_level": l786,
                    "indicator_snapshot": {
                        "rsi14": round(rsi14, 2) if rsi14 is not None else None,
                        "close": round(close_p, 2),
                    },
                    "message": msg,
                }
            )
            r3_detail = f"连续2日收盘低于 {l786 * 0.99:.2f}"
        else:
            in_786_zone = (
                (abs(low_p - l786) / l786 <= 0.012 or abs(close_p - l786) / l786 <= 0.012)
                and close_p >= p_low
            )
            if rsi_mode == "EM_DUAL":
                oversold = (rsi6 is not None and rsi6 <= 20.0) and (rsi12 is not None and rsi12 <= 35.0)
                rsi_val_disp = f"RSI6={rsi6:.1f}/RSI12={rsi12:.1f}" if (rsi6 and rsi12) else "-"
            else:
                oversold = rsi14 is not None and rsi14 <= 30.0
                rsi_val_disp = f"RSI14={rsi14:.1f}" if rsi14 is not None else "-"

            # Also check left-side confirmation: RSI turning up out of oversold + bullish candle
            prev_rsi14 = ind["rsi14"][idx - 1] if idx > 0 else None
            turning_up = (
                prev_rsi14 is not None
                and rsi14 is not None
                and prev_rsi14 <= 30.0
                and rsi14 > 30.0
                and close_p > open_p
            )

            if in_786_zone and (oversold or turning_up):
                r3_triggered = True
                r3_strength = "左侧确认" if turning_up else "左侧观察"
                r3_severity = "warning"
                msg = (
                    f"【深度超卖低吸窗口】指数回探至78.6%深度回撤位（{l786:.2f}）且{rsi_val_disp}进入超卖区，"
                    f"存在{r3_strength}低吸博弈窗口；风险提示：若有效失守78.6%须防范趋势反转。"
                )
                signals.append(
                    {
                        "trade_date": trade_date,
                        "rule_id": "R3_FIB786_RSI",
                        "rule_name": "78.6% + RSI超卖低吸",
                        "strength": r3_strength,
                        "status": "CONFIRMED",
                        "severity": "warning",
                        "index_point": round(close_p, 2),
                        "fib_level": l786,
                        "indicator_snapshot": {
                            "rsi14": round(rsi14, 2) if rsi14 is not None else None,
                            "rsi6": round(rsi6, 2) if rsi6 is not None else None,
                            "rsi12": round(rsi12, 2) if rsi12 is not None else None,
                        },
                        "message": msg,
                    }
                )
                r3_detail = f"触及78.6%({l786:.2f}) · {rsi_val_disp}"
            else:
                dist786 = (close_p - l786) / l786 * 100.0
                r3_detail = f"距78.6%({l786:.2f}) {dist786:+.2f}% · {rsi_val_disp}"
    else:
        r3_detail = "需上涨波段深度回调结构"

    rules_status.append(
        {
            "rule_id": "R3_FIB786_RSI",
            "title": "低吸机会与反转警戒",
            "formula": "78.6%回撤位 + RSI超卖",
            "triggered": r3_triggered,
            "strength": r3_strength,
            "severity": r3_severity,
            "detail": r3_detail,
        }
    )

    return {
        "trade_date": trade_date,
        "muted": False,
        "mute_reason": None,
        "signals": signals,
        "rules_status": rules_status,
    }


def _empty_rules_status(muted: bool = False) -> list[dict[str, Any]]:
    note = "窄幅震荡区已静默" if muted else "等待趋势波段形成"
    return [
        {"rule_id": "R1_FIB618_MA200", "title": "强支撑区域", "formula": "61.8%回撤位 + MA200年线", "triggered": False, "strength": "已静默" if muted else "未触发", "severity": "neutral", "detail": note},
        {"rule_id": "R2_FIB382_MACD", "title": "可能反弹信号", "formula": "38.2%回撤位 + MACD金叉", "triggered": False, "strength": "已静默" if muted else "未触发", "severity": "neutral", "detail": note},
        {"rule_id": "R3_FIB786_RSI", "title": "低吸机会与反转警戒", "formula": "78.6%回撤位 + RSI超卖", "triggered": False, "strength": "已静默" if muted else "未触发", "severity": "neutral", "detail": note},
    ]


def analyze_fibonacci_and_resonance(
    bars: list[dict[str, Any]],
    lookback_history_days: int = 180,
) -> dict[str, Any]:
    """Run full Auto Fib + current resonance evaluation + historical alert log."""
    if len(bars) < 20:
        return {
            "swing": {"valid": False, "is_narrow_range": True, "amplitude_pct": 0.0, "levels": []},
            "latest": {"muted": True, "mute_reason": "历史K线数据不足", "signals": [], "rules_status": _empty_rules_status(True)},
            "history_events": [],
        }

    ind = compute_all_indicators(bars)
    latest_swing = extract_active_swing(bars, ind["atr10"])
    latest_eval = evaluate_resonance_at_index(bars, ind, len(bars) - 1, latest_swing)

    # Scan historical bars for close-confirmed resonance events (edge-triggered to avoid multi-day spam)
    history_events: list[dict[str, Any]] = []
    prev_active_rules: set[str] = set()
    start_scan = max(30, len(bars) - lookback_history_days)
    for i in range(start_scan, len(bars)):
        prefix_swing = extract_active_swing(bars[: i + 1], ind["atr10"][: i + 1])
        ev = evaluate_resonance_at_index(bars, ind, i, prefix_swing)
        cur_active = {sig["rule_id"] for sig in ev["signals"]}
        for sig in ev["signals"]:
            if sig["rule_id"] not in prev_active_rules:
                history_events.append(sig)
        prev_active_rules = cur_active

    # Most recent first
    history_events.reverse()

    return {
        "swing": latest_swing,
        "latest": latest_eval,
        "history_events": history_events[:50],
    }
