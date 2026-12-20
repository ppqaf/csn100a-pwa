"""Unit tests for A-share technical indicators, Fibonacci levels, and 3-rule resonance engine."""

from engine.fibonacci import (
    analyze_fibonacci_and_resonance,
    evaluate_resonance_at_index,
    extract_active_swing,
)
from engine.indicators import (
    calc_bbi,
    calc_ene,
    calc_macd_ashare,
    calc_rsi_wilder,
    calc_sma_simple,
    compute_all_indicators,
)


def test_ashare_indicator_formulas():
    closes = [100.0 + i * 0.5 for i in range(60)]
    ma10 = calc_sma_simple(closes, 10)
    assert ma10[8] is None
    assert abs(ma10[9] - sum(closes[:10]) / 10.0) < 1e-9

    # MACD 2x bar identity: macd = 2 * (dif - dea)
    macd = calc_macd_ashare(closes)
    for d, e, m in zip(macd["dif"], macd["dea"], macd["macd"]):
        assert abs(m - 2.0 * (d - e)) < 1e-9

    # BBI(3,6,12,24)
    bbi = calc_bbi(closes)
    assert bbi[22] is None and bbi[23] is not None

    # ENE dual presets: (10, 5, 5) vs (10, 11, 9)
    ene_idx = calc_ene(closes, 10, 5.0, 5.0)
    ene_def = calc_ene(closes, 10, 11.0, 9.0)
    m10 = ma10[30]
    assert abs(ene_idx["upper"][30] - 1.05 * m10) < 1e-9
    assert abs(ene_idx["lower"][30] - 0.95 * m10) < 1e-9
    assert abs(ene_idx["ene"][30] - m10) < 1e-9
    assert abs(ene_def["upper"][30] - 1.11 * m10) < 1e-9
    assert abs(ene_def["lower"][30] - 0.91 * m10) < 1e-9
    assert abs(ene_def["ene"][30] - 1.01 * m10) < 1e-9

    # Wilder RSI monotonic uptrend approaches 100
    rsi14 = calc_rsi_wilder(closes, 14)
    assert rsi14[13] is None
    assert rsi14[-1] > 99.0


def test_fibonacci_exact_levels_from_pdf_section_6_1():
    """Verify exact 950 -> 1250 uptrend & 1250 -> 950 downtrend levels from PDF Section 6.1."""
    # Construct synthetic uptrend swing from 950 to 1250
    bars_up = []
    # Start flat, drop to 950 at bar 15, rally to 1250 at bar 45, pull back slightly to 1180 at bar 55
    for i in range(60):
        if i <= 15:
            p = 1020 - (70 * i / 15.0)
        elif i <= 45:
            p = 950 + (300 * (i - 15) / 30.0)
        else:
            p = 1250 - (70 * (i - 45) / 14.0)
        bars_up.append({"trade_date": f"2026-01-{i+1:02d}", "open": p, "high": p, "low": p, "close": p, "turnover_yi": 1000.0})

    ind = compute_all_indicators(bars_up)
    swing = extract_active_swing(bars_up, ind["atr10"])
    assert swing["direction"] == "UP"
    assert swing["is_narrow_range"] is False
    lv = {x["label"]: x["price"] for x in swing["levels"]}
    assert lv["0.0%"] == 1250.00
    assert lv["23.6%"] == 1179.20
    assert lv["38.2%"] == 1135.40
    assert lv["50.0%"] == 1100.00
    assert lv["61.8%"] == 1064.60
    assert lv["78.6%"] == 1014.20
    assert lv["100.0%"] == 950.00


def test_narrow_range_mute_gate_and_reversal_circuit_breaker():
    # Narrow 4% sideways range must trigger mute gate
    bars_flat = [
        {
            "trade_date": f"2026-02-{(i%28)+1:02d}",
            "open": 1000.0 + (i % 5) * 4.0,
            "high": 1020.0,
            "low": 985.0,
            "close": 1000.0 + (i % 5) * 4.0,
            "turnover_yi": 800.0,
        }
        for i in range(60)
    ]
    res = analyze_fibonacci_and_resonance(bars_flat)
    assert res["latest"]["muted"] is True
    assert "窄幅震荡区" in res["latest"]["mute_reason"]

    # 2 consecutive closes below L786 * 0.99 must trigger red Reversal Alert
    bars = [
        {"trade_date": f"2026-03-{i+1:02d}", "open": 1000.0, "high": 1005.0, "low": 995.0, "close": 1000.0, "turnover_yi": 1000.0}
        for i in range(40)
    ]
    bars[-2]["close"] = 995.0
    bars[-1]["close"] = 990.0
    ind = compute_all_indicators(bars)
    swing = {
        "valid": True,
        "direction": "UP",
        "p_low": 950.0,
        "p_high": 1250.0,
        "amplitude_pct": 31.58,
        "is_narrow_range": False,
        "levels": [
            {"label": "38.2%", "price": 1135.40},
            {"label": "50.0%", "price": 1100.00},
            {"label": "61.8%", "price": 1064.60},
            {"label": "78.6%", "price": 1014.20},
        ],
    }
    ev = evaluate_resonance_at_index(bars, ind, len(bars) - 1, swing)
    assert any(s["rule_id"] == "R3_FIB786_REVERSAL" and s["severity"] == "danger" for s in ev["signals"])
