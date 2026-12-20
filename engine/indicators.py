"""A-share standard technical indicator engine (Section 5.3).

Strictly aligned with Eastmoney / Tonghuashun / TDX formulas:
- MA(5, 10, 20, 120, 200)
- MACD(12, 26, 9) with 2x histogram: MACD_bar = 2 * (DIF - DEA)
- BBI(3, 6, 12, 24) = (MA3 + MA6 + MA12 + MA24) / 4
- ENE dual presets:
  * Index-adapted (10, 5, 5): UPPER = 1.05 * MA10, LOWER = 0.95 * MA10, ENE = (UPPER + LOWER) / 2
  * Eastmoney default (10, 11, 9): UPPER = 1.11 * MA10, LOWER = 0.91 * MA10, ENE = (UPPER + LOWER) / 2
  * ENE deviation % = (Close - ENE) / ENE * 100
- RSI(6, 12, 24) & RSI(14) via Wilder recursive smoothing SMA(X, N, 1)
- ATR(10) for adaptive ZigZag Fibonacci swing detection
"""

from __future__ import annotations

from typing import Any


def calc_sma_simple(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    running = sum(values[:period])
    out[period - 1] = running / period
    for i in range(period, len(values)):
        running += values[i] - values[i - period]
        out[i] = running / period
    return out


def calc_ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for i in range(1, len(values)):
        out.append(alpha * values[i] + (1.0 - alpha) * out[-1])
    return out


def calc_macd_ashare(
    closes: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict[str, list[float]]:
    """Eastmoney / Tonghuashun / TDX standard MACD with 2x bar."""
    if not closes:
        return {"dif": [], "dea": [], "macd": []}
    ema_fast = calc_ema(closes, fast)
    ema_slow = calc_ema(closes, slow)
    dif = [f - s for f, s in zip(ema_fast, ema_slow)]
    dea = calc_ema(dif, signal)
    macd_bar = [2.0 * (d - e) for d, e in zip(dif, dea)]
    return {"dif": dif, "dea": dea, "macd": macd_bar}


def calc_bbi(closes: list[float], periods: tuple[int, int, int, int] = (3, 6, 12, 24)) -> list[float | None]:
    mas = [calc_sma_simple(closes, p) for p in periods]
    out: list[float | None] = []
    for i in range(len(closes)):
        vals = [m[i] for m in mas]
        if any(v is None for v in vals):
            out.append(None)
        else:
            out.append(sum(v for v in vals if v is not None) / len(periods))
    return out


def calc_ene(
    closes: list[float],
    n: int = 10,
    m1: float = 5.0,
    m2: float = 5.0,
) -> dict[str, list[float | None]]:
    """ENE orbital bands + percentage deviation from midline."""
    ma_n = calc_sma_simple(closes, n)
    upper: list[float | None] = []
    lower: list[float | None] = []
    mid: list[float | None] = []
    dev_pct: list[float | None] = []

    for i, m in enumerate(ma_n):
        if m is None:
            upper.append(None)
            lower.append(None)
            mid.append(None)
            dev_pct.append(None)
        else:
            u = (1.0 + m1 / 100.0) * m
            l = (1.0 - m2 / 100.0) * m
            e = (u + l) / 2.0
            upper.append(u)
            lower.append(l)
            mid.append(e)
            dev_pct.append(((closes[i] - e) / e) * 100.0 if e > 0 else 0.0)

    return {"upper": upper, "lower": lower, "ene": mid, "dev_pct": dev_pct}


def _tdx_sma(values: list[float], n: int, m: int = 1) -> list[float]:
    """TDX / Eastmoney recursive Wilder smoothing: Y_t = (m/n)*X_t + ((n-m)/n)*Y_{t-1}."""
    if not values:
        return []
    out = [values[0]]
    w = m / float(n)
    one_minus_w = 1.0 - w
    for i in range(1, len(values)):
        out.append(w * values[i] + one_minus_w * out[-1])
    return out


def calc_rsi_wilder(closes: list[float], period: int) -> list[float | None]:
    """Eastmoney / Tonghuashun RSI using Wilder SMA(X, N, 1)."""
    n_len = len(closes)
    if n_len == 0:
        return []
    gains = [0.0] * n_len
    abs_changes = [0.0] * n_len
    for i in range(1, n_len):
        diff = closes[i] - closes[i - 1]
        gains[i] = max(diff, 0.0)
        abs_changes[i] = abs(diff)

    avg_gain = _tdx_sma(gains, period, 1)
    avg_abs = _tdx_sma(abs_changes, period, 1)

    out: list[float | None] = [None] * n_len
    for i in range(period, n_len):
        denom = avg_abs[i]
        if denom <= 1e-12:
            out[i] = 50.0
        else:
            out[i] = (avg_gain[i] / denom) * 100.0
    return out


def calc_atr(highs: list[float], lows: list[float], closes: list[float], period: int = 10) -> list[float | None]:
    n_len = len(closes)
    if n_len == 0:
        return []
    trs = [highs[0] - lows[0]]
    for i in range(1, n_len):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    smoothed = _tdx_sma(trs, period, 1)
    return [None if i < period - 1 else smoothed[i] for i in range(n_len)]


def compute_all_indicators(bars: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute the complete indicator suite on a daily OHLC bar sequence."""
    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]

    ma5 = calc_sma_simple(closes, 5)
    ma10 = calc_sma_simple(closes, 10)
    ma20 = calc_sma_simple(closes, 20)
    ma120 = calc_sma_simple(closes, 120)
    ma200 = calc_sma_simple(closes, 200)
    macd = calc_macd_ashare(closes, 12, 26, 9)
    bbi = calc_bbi(closes, (3, 6, 12, 24))
    ene_index = calc_ene(closes, 10, 5.0, 5.0)
    ene_default = calc_ene(closes, 10, 11.0, 9.0)
    rsi6 = calc_rsi_wilder(closes, 6)
    rsi12 = calc_rsi_wilder(closes, 12)
    rsi24 = calc_rsi_wilder(closes, 24)
    rsi14 = calc_rsi_wilder(closes, 14)
    atr10 = calc_atr(highs, lows, closes, 10)

    return {
        "ma5": ma5,
        "ma10": ma10,
        "ma20": ma20,
        "ma120": ma120,
        "ma200": ma200,
        "dif": macd["dif"],
        "dea": macd["dea"],
        "macd": macd["macd"],
        "bbi": bbi,
        "ene_index": ene_index,
        "ene_default": ene_default,
        "rsi6": rsi6,
        "rsi12": rsi12,
        "rsi24": rsi24,
        "rsi14": rsi14,
        "atr10": atr10,
    }
