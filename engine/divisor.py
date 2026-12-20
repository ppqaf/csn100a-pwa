"""CSI standard Divisor Adjustment engine (除数修正法与公司行为处理).

Implements Section 2.3 & 2.4 of the CSN100A specification:
- Paasche composite index formula: I_t = (sum(P_i * Q_adj_i * WF_i) / D_t) * BASE_POINT
- Core continuity identity: D_new = D_old * (M_after / M_before)
- Six A-share corporate action types:
  1. Cash dividend (除息): Price index does NOT adjust divisor; Total Return index DOES adjust.
  2. Bonus / Capitalization / Split (送股/转增/拆股): Adjust price & shares; micro-adjust divisor for rounding.
  3. Rights issue (配股): Compute ex-rights reference price, increase shares, scale divisor up.
  4. Non-price share changes (增发/债转股/注销/解禁): Trigger immediate adjustment only when cumulative >= 5%.
  5. Suspension (停牌): Carry forward prev_close; adjust divisor only upon removal.
  6. Constituent swap & Quarterly rebalancing: Update constituents / WF_i and scale divisor so index point is seamless.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import re
from typing import Any

from .config import BASE_POINT
from .weighting import compute_csi_weight_factors


@dataclass
class PositionState:
    code: str
    name: str
    price: float
    adj_shares: float
    weight_factor: float = 1.0

    @property
    def raw_mcap(self) -> float:
        return self.price * self.adj_shares

    @property
    def adj_mcap(self) -> float:
        return self.price * self.adj_shares * self.weight_factor


@dataclass
class DivisorAdjustmentRecord:
    effective_date: str
    index_track: str  # "PRICE" | "TR" | "EW"
    event_type: str
    affected_code: str
    affected_name: str
    mcap_before: float
    mcap_after: float
    divisor_before: float
    divisor_after: float
    index_point_before: float
    index_point_after: float
    details: dict[str, Any] = field(default_factory=dict)


def calc_total_adj_mcap(positions: dict[str, PositionState]) -> float:
    return sum(pos.adj_mcap for pos in positions.values())


def calc_index_point(
    positions: dict[str, PositionState],
    divisor: float,
    base_point: float = BASE_POINT,
) -> float:
    if divisor <= 0:
        raise ValueError(f"Divisor must be positive, got {divisor}")
    return (calc_total_adj_mcap(positions) / divisor) * base_point


def adjust_divisor(divisor_old: float, mcap_before: float, mcap_after: float) -> float:
    """Apply CSI divisor adjustment formula: D_new = D_old * (M_after / M_before)."""
    if mcap_before <= 0 or mcap_after <= 0:
        raise ValueError(f"Adjusted market cap must be positive: before={mcap_before}, after={mcap_after}")
    return divisor_old * (mcap_after / mcap_before)


def parse_tencent_fh_content(fh_content: str) -> dict[str, float]:
    """Parse Chinese dividend/bonus text like '10派4.75元', '10转3派2.5元', '10送2转3派1.2元'.

    Returns per-share cash_div (元), bonus_ratio (送股比例), transfer_ratio (转增比例).
    """
    cash_per_share = 0.0
    bonus_ratio = 0.0
    transfer_ratio = 0.0
    if not fh_content:
        return {"cash_div": 0.0, "bonus_ratio": 0.0, "transfer_ratio": 0.0}

    # Base unit (almost always 10 shares, occasionally 1)
    base_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:股)?(?:送|转|派)", fh_content)
    unit = float(base_match.group(1)) if base_match else 10.0
    if unit <= 0:
        unit = 10.0

    m_cash = re.search(r"派\s*(\d+(?:\.\d+)?)", fh_content)
    if m_cash:
        cash_per_share = float(m_cash.group(1)) / unit

    m_bonus = re.search(r"送\s*(\d+(?:\.\d+)?)", fh_content)
    if m_bonus:
        bonus_ratio = float(m_bonus.group(1)) / unit

    m_trans = re.search(r"转\s*(\d+(?:\.\d+)?)", fh_content)
    if m_trans:
        transfer_ratio = float(m_trans.group(1)) / unit

    return {
        "cash_div": round(cash_per_share, 6),
        "bonus_ratio": round(bonus_ratio, 6),
        "transfer_ratio": round(transfer_ratio, 6),
    }


def apply_cash_dividend(
    positions: dict[str, PositionState],
    divisor_price: float,
    divisor_tr: float,
    code: str,
    cash_div_per_share: float,
    effective_date: str,
    base_point: float = BASE_POINT,
) -> tuple[float, float, list[DivisorAdjustmentRecord]]:
    """Apply cash dividend before ex-div open.

    - Price Index (CSN100A): Does NOT adjust divisor (point drops naturally on ex-div).
    - Total Return Index (CSN100A-TR): Adjusts divisor down using ex-div reference price
      so index point remains continuous (equivalent to CSI chained TR formula).
    """
    if code not in positions or cash_div_per_share <= 0:
        return divisor_price, divisor_tr, []

    pos = positions[code]
    mcap_before = calc_total_adj_mcap(positions)
    pt_tr_before = (mcap_before / divisor_tr) * base_point

    old_price = pos.price
    ex_ref_price = round(max(old_price - cash_div_per_share, 0.01), 2)
    pos.price = ex_ref_price
    mcap_after = calc_total_adj_mcap(positions)

    # Price index keeps divisor unchanged
    new_divisor_price = divisor_price
    # Total Return index lowers divisor to keep index level unbroken
    new_divisor_tr = adjust_divisor(divisor_tr, mcap_before, mcap_after)
    pt_tr_after = (mcap_after / new_divisor_tr) * base_point

    records = [
        DivisorAdjustmentRecord(
            effective_date=effective_date,
            index_track="TR",
            event_type="CASH_DIVIDEND",
            affected_code=code,
            affected_name=pos.name,
            mcap_before=mcap_before,
            mcap_after=mcap_after,
            divisor_before=divisor_tr,
            divisor_after=new_divisor_tr,
            index_point_before=pt_tr_before,
            index_point_after=pt_tr_after,
            details={
                "cash_div_per_share": cash_div_per_share,
                "prev_close": old_price,
                "ex_ref_price": ex_ref_price,
                "price_index_divisor_changed": False,
            },
        )
    ]
    return new_divisor_price, new_divisor_tr, records


def apply_bonus_or_split(
    positions: dict[str, PositionState],
    divisor: float,
    code: str,
    split_ratio: float,
    effective_date: str,
    index_track: str = "PRICE",
    cash_div_per_share: float = 0.0,
    base_point: float = BASE_POINT,
) -> tuple[float, DivisorAdjustmentRecord | None]:
    """Apply stock bonus / capitalization / split (送股/转增/拆股).

    Ex-rights price = (prev_close - cash_div) / (1 + split_ratio), rounded to 0.01 (SSE/SZSE tick).
    Shares multiplied by (1 + split_ratio).
    Divisor micro-adjusted to absorb exchange rounding (or cash_div for TR track).
    """
    if code not in positions or split_ratio <= 0:
        return divisor, None

    pos = positions[code]
    mcap_before = calc_total_adj_mcap(positions)
    pt_before = (mcap_before / divisor) * base_point

    old_price = pos.price
    old_shares = pos.adj_shares
    # For Price track, cash_div is excluded from divisor adjustment; only split rounding adjusts divisor
    # Wait: if cash_div occurs on the exact same day as bonus/split:
    # Price track adjusts only for split_ratio & tick rounding, not cash_div drop;
    # TR track adjusts for the full ex-ref price drop including cash_div.
    if index_track == "PRICE":
        ex_split_only_price = round(old_price / (1.0 + split_ratio), 2)
        pos.price = ex_split_only_price
        pos.adj_shares = old_shares * (1.0 + split_ratio)
        mcap_after = calc_total_adj_mcap(positions)
        new_divisor = adjust_divisor(divisor, mcap_before, mcap_after)
        # Then apply natural ex-div price drop if cash_div > 0
        if cash_div_per_share > 0:
            pos.price = round((old_price - cash_div_per_share) / (1.0 + split_ratio), 2)
        pt_after = (mcap_after / new_divisor) * base_point
    else:
        ex_ref_price = round((old_price - cash_div_per_share) / (1.0 + split_ratio), 2)
        pos.price = ex_ref_price
        pos.adj_shares = old_shares * (1.0 + split_ratio)
        mcap_after = calc_total_adj_mcap(positions)
        new_divisor = adjust_divisor(divisor, mcap_before, mcap_after)
        pt_after = (mcap_after / new_divisor) * base_point

    rec = DivisorAdjustmentRecord(
        effective_date=effective_date,
        index_track=index_track,
        event_type="BONUS_SPLIT",
        affected_code=code,
        affected_name=pos.name,
        mcap_before=mcap_before,
        mcap_after=mcap_after,
        divisor_before=divisor,
        divisor_after=new_divisor,
        index_point_before=pt_before,
        index_point_after=pt_after,
        details={
            "split_ratio": split_ratio,
            "cash_div_per_share": cash_div_per_share,
            "old_price": old_price,
            "new_price": pos.price,
            "old_shares": old_shares,
            "new_shares": pos.adj_shares,
        },
    )
    return new_divisor, rec


def apply_rights_issue(
    positions: dict[str, PositionState],
    divisor: float,
    code: str,
    rights_ratio: float,
    rights_price: float,
    effective_date: str,
    cash_div_per_share: float = 0.0,
    index_track: str = "PRICE",
    base_point: float = BASE_POINT,
) -> tuple[float, DivisorAdjustmentRecord | None]:
    """Apply Rights Issue (配股):

    P_ex = ((P_prev - cash_div) + P_rights * rights_ratio) / (1 + rights_ratio)
    Q_new = Q_old * (1 + rights_ratio)
    Divisor MUST scale up because new subscription capital increases adjusted market cap.
    """
    if code not in positions or rights_ratio <= 0:
        return divisor, None

    pos = positions[code]
    mcap_before = calc_total_adj_mcap(positions)
    pt_before = (mcap_before / divisor) * base_point

    old_price = pos.price
    old_shares = pos.adj_shares
    eff_cash = cash_div_per_share if index_track != "PRICE" else 0.0
    ex_ref_price = round(
        ((old_price - eff_cash) + rights_price * rights_ratio) / (1.0 + rights_ratio),
        2,
    )
    pos.price = ex_ref_price
    pos.adj_shares = old_shares * (1.0 + rights_ratio)

    mcap_after = calc_total_adj_mcap(positions)
    new_divisor = adjust_divisor(divisor, mcap_before, mcap_after)
    pt_after = (mcap_after / new_divisor) * base_point

    rec = DivisorAdjustmentRecord(
        effective_date=effective_date,
        index_track=index_track,
        event_type="RIGHTS_ISSUE",
        affected_code=code,
        affected_name=pos.name,
        mcap_before=mcap_before,
        mcap_after=mcap_after,
        divisor_before=divisor,
        divisor_after=new_divisor,
        index_point_before=pt_before,
        index_point_after=pt_after,
        details={
            "rights_ratio": rights_ratio,
            "rights_price": rights_price,
            "old_price": old_price,
            "ex_ref_price": ex_ref_price,
            "old_shares": old_shares,
            "new_shares": pos.adj_shares,
        },
    )
    return new_divisor, rec


def apply_share_change(
    positions: dict[str, PositionState],
    divisor: float,
    code: str,
    new_adj_shares: float,
    effective_date: str,
    is_regular_review: bool = False,
    index_track: str = "PRICE",
    base_point: float = BASE_POINT,
) -> tuple[float, DivisorAdjustmentRecord | None]:
    """Apply non-price share change (增发/债转股/注销/解禁).

    Per CSI rules (Section 2.4):
    - Temporary adjustment only triggers if |delta_shares / old_shares| >= 5%
    - Changes < 5% are deferred to semi-annual regular review (June/December).
    """
    if code not in positions or new_adj_shares <= 0:
        return divisor, None

    pos = positions[code]
    change_ratio = abs(new_adj_shares - pos.adj_shares) / pos.adj_shares
    if not is_regular_review and change_ratio < 0.05:
        return divisor, None

    mcap_before = calc_total_adj_mcap(positions)
    pt_before = (mcap_before / divisor) * base_point
    old_shares = pos.adj_shares
    pos.adj_shares = new_adj_shares
    mcap_after = calc_total_adj_mcap(positions)
    new_divisor = adjust_divisor(divisor, mcap_before, mcap_after)
    pt_after = (mcap_after / new_divisor) * base_point

    rec = DivisorAdjustmentRecord(
        effective_date=effective_date,
        index_track=index_track,
        event_type="SHARE_CHANGE",
        affected_code=code,
        affected_name=pos.name,
        mcap_before=mcap_before,
        mcap_after=mcap_after,
        divisor_before=divisor,
        divisor_after=new_divisor,
        index_point_before=pt_before,
        index_point_after=pt_after,
        details={
            "old_shares": old_shares,
            "new_shares": new_adj_shares,
            "change_pct": round(change_ratio * 100.0, 2),
            "is_regular_review": is_regular_review,
        },
    )
    return new_divisor, rec


def apply_rebalance(
    positions: dict[str, PositionState],
    divisor: float,
    target_weights: dict[str, float],
    effective_date: str,
    index_track: str = "PRICE",
    event_type: str = "QUARTERLY_REBALANCE",
    base_point: float = BASE_POINT,
) -> tuple[float, dict[str, float], DivisorAdjustmentRecord]:
    """Quarterly or special rebalance using CSI WF_i normalization + divisor scaling.

    Matches Section 2.4 worked example:
      r_i = target_weight_i / raw_mcap_i
      WF_i = r_i / max(r)  in (0, 1]
      D_new = D_old * (M_after / M_before)
    Index point before and after rebalance is identical to floating-point precision.
    """
    mcap_before = calc_total_adj_mcap(positions)
    pt_before = (mcap_before / divisor) * base_point

    raw_mcaps = {code: pos.raw_mcap for code, pos in positions.items()}
    new_wfs = compute_csi_weight_factors(target_weights, raw_mcaps)

    for code, wf in new_wfs.items():
        positions[code].weight_factor = wf

    mcap_after = calc_total_adj_mcap(positions)
    new_divisor = adjust_divisor(divisor, mcap_before, mcap_after)
    pt_after = (mcap_after / new_divisor) * base_point

    rec = DivisorAdjustmentRecord(
        effective_date=effective_date,
        index_track=index_track,
        event_type=event_type,
        affected_code="ALL",
        affected_name="全样本再平衡",
        mcap_before=mcap_before,
        mcap_after=mcap_after,
        divisor_before=divisor,
        divisor_after=new_divisor,
        index_point_before=pt_before,
        index_point_after=pt_after,
        details={
            "constituent_count": len(positions),
            "wf_min": round(min(new_wfs.values()), 6),
            "wf_max": round(max(new_wfs.values()), 6),
        },
    )
    return new_divisor, new_wfs, rec


def is_quarterly_rebalance_date(trade_date: str, prev_trade_date: str | None) -> bool:
    """Check if trade_date is the first trading day after the 2nd Friday of Mar/Jun/Sep/Dec."""
    dt = datetime.strptime(trade_date, "%Y-%m-%d").date()
    if dt.month not in (3, 6, 9, 12):
        return False

    # Find the 2nd Friday of dt.year, dt.month
    first_day_wd = datetime(dt.year, dt.month, 1).weekday()  # Mon=0 .. Fri=4
    days_to_first_friday = (4 - first_day_wd) % 7
    second_friday_day = 1 + days_to_first_friday + 7
    second_friday = datetime(dt.year, dt.month, second_friday_day).date()

    if dt <= second_friday:
        return False
    if prev_trade_date is None:
        return False
    prev_dt = datetime.strptime(prev_trade_date, "%Y-%m-%d").date()
    return prev_dt <= second_friday < dt


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
