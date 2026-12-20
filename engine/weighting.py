"""CSN100A weighting algorithms (Scheme 1 & Scheme 3) and 7 risk-redline auditor."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from .config import CONSTITUENTS_FILE, RISK_LIMITS, SECTOR_QUOTAS


def load_constituents_config(path: Path | str = CONSTITUENTS_FILE) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_initial_weights(constituents: list[dict[str, Any]]) -> dict[str, float]:
    """Normalize displayed initial weights to exact 100.0000% (4-decimal precision check)."""
    total = sum(float(c["initial_weight"]) for c in constituents)
    if total <= 0:
        raise ValueError("Total initial weight must be positive")
    return {c["code"]: round(float(c["initial_weight"]) / total * 100.0, 6) for c in constituents}


def compute_scheme3_equal_weights(constituents: list[dict[str, Any]]) -> dict[str, float]:
    """Scheme 3: Sector-Quota Equal Weight (赛道定额等权法).

    w_i* = SECTOR_QUOTAS[sector] / count_in_sector.
    S1: 1.00%, S2: 1.00%, S3: 1.25%, S4: 0.9375%, S5: 1.0833%, S6: 0.9091%, S7: 0.75%.
    """
    sector_counts: dict[str, int] = {}
    for c in constituents:
        s = c["sector"]
        sector_counts[s] = sector_counts.get(s, 0) + 1

    weights: dict[str, float] = {}
    for c in constituents:
        s = c["sector"]
        weights[c["code"]] = SECTOR_QUOTAS[s] / sector_counts[s]
    return weights


def compute_scheme1_capped_weights(
    constituents: list[dict[str, Any]],
    float_mcaps: dict[str, float],
    max_iter: int = 200,
    tol: float = 1e-8,
) -> dict[str, float]:
    """Scheme 1: Purity & Sector-Quota Constrained Free-Float Capped Weighting.

    Step 1: Base_i = float_mcap_i * (purity_i / 100.0)
    Step 2: Allocate rigid sector quotas (S1 25%, S2 16%, S3 15%, S4 15%, S5 13%, S6 10%, S7 6%).
    Step 3: Iteratively cap and redistribute overflow within each sector (and globally for Top5/Top10/L2):
      - Regular single stock <= 3.0%
      - S7 single stock <= 1.5%
      - S5 hub stocks (长江电力 + 国投电力) combined <= 4.55% (35% of S5)
      - Top 5 combined <= 13.0%
      - Top 10 combined <= 22.0%
      - CSI L2 industry combined <= 30.0%
    """
    by_sector: dict[str, list[dict[str, Any]]] = {s: [] for s in SECTOR_QUOTAS}
    meta: dict[str, dict[str, Any]] = {}
    for c in constituents:
        by_sector[c["sector"]].append(c)
        meta[c["code"]] = c

    # Step 1 & 2: Sector-level initial allocation by purity-adjusted float mcap
    weights: dict[str, float] = {}
    for sector, items in by_sector.items():
        quota = SECTOR_QUOTAS[sector]
        raw_scores: dict[str, float] = {}
        for c in items:
            code = c["code"]
            mcap = max(float(float_mcaps.get(code, 0.0)), 1e-6)
            purity = max(float(c["purity"]), 1.0) / 100.0
            raw_scores[code] = mcap * purity
        score_sum = sum(raw_scores.values())
        for c in items:
            code = c["code"]
            weights[code] = quota * (raw_scores[code] / score_sum)

    def single_cap(code: str) -> float:
        return RISK_LIMITS["single_s7_max"] if meta[code]["sector"] == "S7" else RISK_LIMITS["single_regular_max"]

    def redistribute_within_sector(sector: str, locked: set[str], overflow: float) -> None:
        if overflow <= 0:
            return
        candidates = [c["code"] for c in by_sector[sector] if c["code"] not in locked]
        if not candidates:
            return
        cand_sum = sum(weights[code] for code in candidates)
        if cand_sum <= 0:
            add = overflow / len(candidates)
            for code in candidates:
                weights[code] += add
        else:
            for code in candidates:
                weights[code] += overflow * (weights[code] / cand_sum)

    # Step 3: Iterative overflow capping
    for _ in range(max_iter):
        changed = False

        # 3a. Single-stock cap inside each sector
        for sector, items in by_sector.items():
            locked: set[str] = set()
            for _inner in range(30):
                overflow = 0.0
                newly_locked = False
                for c in items:
                    code = c["code"]
                    cap = single_cap(code)
                    if weights[code] > cap + tol:
                        overflow += weights[code] - cap
                        weights[code] = cap
                        locked.add(code)
                        newly_locked = True
                        changed = True
                if overflow > tol:
                    redistribute_within_sector(sector, locked, overflow)
                if not newly_locked:
                    break

        # 3b. S5 basin reservoir hub combined cap <= 4.55%
        s5_hubs = [c["code"] for c in by_sector["S5"] if c.get("is_s5_hub")]
        hub_sum = sum(weights[code] for code in s5_hubs)
        hub_cap = RISK_LIMITS["s5_hub_max_weight"]
        if hub_sum > hub_cap + tol:
            scale = hub_cap / hub_sum
            overflow = hub_sum - hub_cap
            for code in s5_hubs:
                weights[code] *= scale
            redistribute_within_sector("S5", set(s5_hubs), overflow)
            changed = True

        # 3c. Top 5 <= 13.0% and Top 10 <= 22.0%
        for top_k, limit_key in ((5, "top5_max"), (10, "top10_max")):
            ranked = sorted(weights.keys(), key=lambda k: weights[k], reverse=True)
            top_codes = ranked[:top_k]
            top_sum = sum(weights[k] for k in top_codes)
            cap = RISK_LIMITS[limit_key]
            if top_sum > cap + tol:
                scale = cap / top_sum
                for code in top_codes:
                    excess = weights[code] * (1.0 - scale)
                    weights[code] *= scale
                    sec = meta[code]["sector"]
                    sec_locked = {k for k in top_codes if meta[k]["sector"] == sec}
                    if sec == "S5":
                        sec_locked |= set(s5_hubs)
                    redistribute_within_sector(sec, sec_locked, excess)
                changed = True

        # 3d. CSI L2 industry <= 30.0%
        ind_sums: dict[str, float] = {}
        for code, w in weights.items():
            ind = meta[code]["csi_l2"]
            ind_sums[ind] = ind_sums.get(ind, 0.0) + w
        ind_cap = RISK_LIMITS["csi_l2_max"]
        for ind, total_ind in ind_sums.items():
            if total_ind > ind_cap + tol:
                scale = ind_cap / total_ind
                ind_codes = [k for k in weights if meta[k]["csi_l2"] == ind]
                for code in ind_codes:
                    excess = weights[code] * (1.0 - scale)
                    weights[code] *= scale
                    sec = meta[code]["sector"]
                    sec_locked = {k for k in ind_codes if meta[k]["sector"] == sec}
                    redistribute_within_sector(sec, sec_locked, excess)
                changed = True

        if not changed:
            break

    # Final normalization to exact 100.0%
    grand = sum(weights.values())
    return {k: v / grand * 100.0 for k, v in weights.items()}


def compute_csi_weight_factors(
    target_weights: dict[str, float],
    raw_float_mcaps: dict[str, float],
) -> dict[str, float]:
    """Compute CSI standard weight factors WF_i in (0, 1].

    Formula from Section 2.4:
      r_i = target_weight_i / raw_float_mcap_i
      WF_i = r_i / max(r)
    """
    ratios: dict[str, float] = {}
    for code, tw in target_weights.items():
        mcap = float(raw_float_mcaps[code])
        if mcap <= 0:
            raise ValueError(f"Non-positive raw float mcap for {code}: {mcap}")
        ratios[code] = tw / mcap
    max_ratio = max(ratios.values())
    return {code: r / max_ratio for code, r in ratios.items()}


def audit_portfolio_metrics(
    constituents: list[dict[str, Any]],
    weights_pct: dict[str, float],
) -> dict[str, Any]:
    """Compute institutional portfolio diagnostics & audit all 7 hard risk redlines."""
    w_list = sorted(
        ((c["code"], c["name"], c["sector"], float(weights_pct[c["code"]]), c) for c in constituents),
        key=lambda x: x[3],
        reverse=True,
    )
    total_w = sum(x[3] for x in w_list)

    # HHI (on 0-100 scale, so HHI = sum(w_i%^2)) and effective stocks N_eff = 10000 / HHI
    hhi = sum(x[3] ** 2 for x in w_list)
    n_eff = (total_w ** 2) / hhi if hhi > 0 else 0.0

    # Weighted TTM dividend yield, weighted purity, harmonic PE(TTM)
    weighted_div = sum((x[3] / total_w) * float(x[4]["dividend_yield"]) for x in w_list)
    weighted_purity = sum((x[3] / total_w) * float(x[4]["purity"]) for x in w_list)
    inv_pe_sum = sum(
        (x[3] / total_w) / float(x[4]["pe_ttm"])
        for x in w_list
        if x[4].get("pe_ttm") and float(x[4]["pe_ttm"]) > 0
    )
    harmonic_pe = (1.0 / inv_pe_sum) if inv_pe_sum > 0 else 0.0

    # Sector totals & drifts
    sector_weights: dict[str, float] = {s: 0.0 for s in SECTOR_QUOTAS}
    csi_l2_weights: dict[str, float] = {}
    s5_hubs = []
    regular_max = (0.0, "")
    s7_max = (0.0, "")
    limit20_weight = 0.0

    for code, name, sec, w, c in w_list:
        sector_weights[sec] = sector_weights.get(sec, 0.0) + w
        ind = c["csi_l2"]
        csi_l2_weights[ind] = csi_l2_weights.get(ind, 0.0) + w
        if c.get("is_s5_hub"):
            s5_hubs.append({"code": code, "name": name, "weight": round(w, 4)})
        if sec == "S7":
            if w > s7_max[0]:
                s7_max = (w, f"{name}({code})")
        else:
            if w > regular_max[0]:
                regular_max = (w, f"{name}({code})")
        if float(c.get("limit_pct", 10)) >= 20:
            limit20_weight += w

    top5_w = sum(x[3] for x in w_list[:5])
    top10_w = sum(x[3] for x in w_list[:10])
    s5_hub_w = sum(h["weight"] for h in s5_hubs)
    s7_w = sector_weights.get("S7", 0.0)
    max_ind_name, max_ind_w = max(csi_l2_weights.items(), key=lambda kv: kv[1])
    max_sector_drift = max(abs(sector_weights[s] - SECTOR_QUOTAS[s]) for s in SECTOR_QUOTAS)
    theoretical_max_move = (100.0 - limit20_weight) * 0.10 + limit20_weight * 0.20

    redlines = [
        {
            "id": "R1",
            "name": "常规单票权重上限",
            "limit": "≤ 3.00%",
            "actual": f"{regular_max[0]:.2f}%",
            "detail": regular_max[1],
            "passed": regular_max[0] <= RISK_LIMITS["single_regular_max"] + 1e-4,
        },
        {
            "id": "R2",
            "name": "算力单票权重上限",
            "limit": "≤ 1.50%",
            "actual": f"{s7_max[0]:.2f}%",
            "detail": s7_max[1],
            "passed": s7_max[0] <= RISK_LIMITS["single_s7_max"] + 1e-4,
        },
        {
            "id": "R3",
            "name": "广义算力合计硬封顶",
            "limit": "锚定6.0% / 硬顶≤8.0%",
            "actual": f"{s7_w:.2f}%",
            "detail": f"偏离目标 {s7_w - 6.0:+.2f}%",
            "passed": s7_w <= RISK_LIMITS["s7_hard_cap"] + 1e-4,
        },
        {
            "id": "R4",
            "name": "S5流域水库枢纽封顶",
            "limit": "≤ 2只 且 ≤ 4.55%",
            "actual": f"{len(s5_hubs)}只 / {s5_hub_w:.2f}%",
            "detail": " + ".join(f"{h['name']}{h['weight']:.2f}%" for h in s5_hubs),
            "passed": (
                len(s5_hubs) <= RISK_LIMITS["s5_hub_max_count"]
                and s5_hub_w <= RISK_LIMITS["s5_hub_max_weight"] + 1e-4
            ),
        },
        {
            "id": "R5",
            "name": "前五大权重集中度",
            "limit": "≤ 13.00%",
            "actual": f"{top5_w:.2f}%",
            "detail": "、".join(x[1] for x in w_list[:5]),
            "passed": top5_w <= RISK_LIMITS["top5_max"] + 1e-4,
        },
        {
            "id": "R6",
            "name": "前十大权重集中度",
            "limit": "≤ 22.00%",
            "actual": f"{top10_w:.2f}%",
            "detail": f"前十占全指 {top10_w:.2f}%",
            "passed": top10_w <= RISK_LIMITS["top10_max"] + 1e-4,
        },
        {
            "id": "R7",
            "name": "中证二级行业单行业上限",
            "limit": "≤ 30.00%",
            "actual": f"{max_ind_w:.2f}%",
            "detail": f"最大行业：{max_ind_name}",
            "passed": max_ind_w <= RISK_LIMITS["csi_l2_max"] + 1e-4,
        },
    ]

    return {
        "total_weight": round(total_w, 4),
        "hhi": round(hhi, 2),
        "effective_stocks": round(n_eff, 2),
        "weighted_dividend_yield": round(weighted_div, 2),
        "weighted_purity": round(weighted_purity, 2),
        "harmonic_pe": round(harmonic_pe, 2),
        "top5_weight": round(top5_w, 2),
        "top10_weight": round(top10_w, 2),
        "max_sector_drift": round(max_sector_drift, 2),
        "needs_special_rebalance": (
            max_sector_drift > RISK_LIMITS["sector_drift_trigger"]
            or s7_w > RISK_LIMITS["s7_hard_cap"]
        ),
        "theoretical_daily_limit_pct": round(theoretical_max_move, 2),
        "sector_weights": {k: round(v, 2) for k, v in sector_weights.items()},
        "csi_l2_weights": {
            k: round(v, 2) for k, v in sorted(csi_l2_weights.items(), key=lambda kv: kv[1], reverse=True)
        },
        "redlines": redlines,
        "all_redlines_passed": all(r["passed"] for r in redlines),
    }
