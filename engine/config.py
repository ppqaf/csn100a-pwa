"""CSN100A (六张网100指数) engine configuration and regulatory constants."""

from __future__ import annotations

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
DATA_DIR = ROOT_DIR / "data"
WEB_PUBLIC_DATA_DIR = ROOT_DIR / "web" / "public" / "data"

CONSTITUENTS_FILE = CONFIG_DIR / "constituents.json"
MANUAL_EVENTS_FILE = CONFIG_DIR / "manual_events.json"
DB_FILE = DATA_DIR / "csn100a.db"

INDEX_CODE = "CSN100A"
INDEX_NAME = "六张网100指数"
BASE_DATE = "2026-12-11"
BASE_POINT = 1000.0

# Seven sector rigid target quotas (%)
SECTOR_QUOTAS: dict[str, float] = {
    "S1": 25.0,
    "S2": 16.0,
    "S3": 15.0,
    "S4": 15.0,
    "S5": 13.0,
    "S6": 10.0,
    "S7": 6.0,
}

# Seven hard risk redlines (Section 1.1)
RISK_LIMITS = {
    "single_regular_max": 3.0,       # 常规单票权重上限 ≤ 3.0%
    "single_s7_max": 1.5,            # 算力单票权重上限 ≤ 1.5%
    "s7_target": 6.0,                # 广义算力目标锚定 6.0%
    "s7_hard_cap": 8.0,              # 广义算力硬封顶 ≤ 8.0%
    "s5_hub_max_count": 2,           # S5流域水库枢纽 ≤ 2只
    "s5_hub_max_weight": 4.55,       # 合计不超过S5权重35% (13% * 35% = 4.55%)
    "top5_max": 13.0,                # 前五大权重合计 ≤ 13.0%
    "top10_max": 22.0,               # 前十大权重合计 ≤ 22.0%
    "csi_l2_max": 30.0,              # 中证二级行业单行业上限 ≤ 30.0%
    "sector_drift_trigger": 1.0,     # 赛道权重漂移超过 ±1% 触发特别再平衡
    "daily_circuit_breaker": 12.0,   # 单日异常熔断校验阈值 ±12% (理论极限 ±11.40%)
    "min_valid_stocks": 95,          # 单批次有效股票数低于95只丢弃帧
}

# Historical backfill lookback window (trading days) to satisfy MA200 + EMA26 + Auto Fib
BACKFILL_TRADING_DAYS = 360

# Network headers & batch sizing
TENCENT_BATCH_SIZE = 50
HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
}


def stock_prefix(code: str) -> str:
    """Return sh/sz prefix for 6-digit A-share code."""
    return "sh" if code.startswith(("6", "9")) else "sz"


def tencent_symbol(code: str) -> str:
    return f"{stock_prefix(code)}{code}"


def eastmoney_secid(code: str) -> str:
    """1. for Shanghai (incl. STAR 688), 0. for Shenzhen (incl. ChiNext 300/301)."""
    market = "1" if code.startswith(("6", "9")) else "0"
    return f"{market}.{code}"
