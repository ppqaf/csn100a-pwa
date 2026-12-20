"""CLI entrypoint for CSN100A index engine.

Usage:
  python -m engine.run update     # Fetch real A-share data, rebuild/update DB, export PWA JSON
  python -m engine.run status     # Print latest index snapshot and redline health from exported JSON
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import BACKFILL_TRADING_DAYS, WEB_PUBLIC_DATA_DIR
from .pipeline import run_full_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="CSN100A (六张网100指数) Quantitative Engine CLI")
    parser.add_argument(
        "command",
        choices=["update", "status"],
        default="update",
        nargs="?",
        help="Command to execute",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=BACKFILL_TRADING_DAYS + 20,
        help="Historical trading days to fetch (default: 380)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    if args.command == "update":
        summary = run_full_pipeline(days=args.days)
        p = summary["tracks"]["price"]
        tr = summary["tracks"]["tr"]
        ew = summary["tracks"]["ew"]
        print(
            f"[CSN100A] Updated {summary['latest_trade_date']} | "
            f"Price: {p['close']:.2f} ({p['change_pct']:+.2f}%) | "
            f"TR: {tr['close']:.2f} ({tr['change_pct']:+.2f}%) | "
            f"EW: {ew['close']:.2f} ({ew['change_pct']:+.2f}%) | "
            f"Redlines OK: {summary['risk_audit']['all_redlines_passed']}"
        )
        return 0

    if args.command == "status":
        summary_file = WEB_PUBLIC_DATA_DIR / "summary.json"
        if not summary_file.exists():
            print("No exported data found yet. Run: python -m engine.run update")
            return 1
        data = json.loads(summary_file.read_text(encoding="utf-8"))
        print(json.dumps(
            {
                "latest_trade_date": data["latest_trade_date"],
                "tracks": data["tracks"],
                "risk_audit": {
                    "hhi": data["risk_audit"]["hhi"],
                    "effective_stocks": data["risk_audit"]["effective_stocks"],
                    "all_redlines_passed": data["risk_audit"]["all_redlines_passed"],
                },
                "fib_swing": data["fibonacci"]["price"]["swing"]["direction_label"],
                "active_signals": len(data["fibonacci"]["price"]["latest"]["signals"]),
            },
            ensure_ascii=False,
            indent=2,
        ))
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
