"""Unit tests for CSI Divisor Adjustment engine matching PDF Section 2.4 worked examples."""

from engine.divisor import (
    PositionState,
    apply_bonus_or_split,
    apply_cash_dividend,
    apply_rebalance,
    apply_rights_issue,
    apply_share_change,
    calc_index_point,
    calc_total_adj_mcap,
    is_quarterly_rebalance_date,
    parse_tencent_fh_content,
)


def _mini_portfolio() -> tuple[dict[str, PositionState], float]:
    """PDF Section 2.4 exact 3-stock mini index:
    A (国电南瑞): 25.00 * 100 * 1.0 = 2500
    B (长江电力): 30.00 * 100 * 0.8 = 2400
    C (中国建筑):  6.00 * 500 * 1.0 = 3000
    M_0 = 7900.00, Base = 1000.00, D_0 = 7900.00 (equivalent to D=7.9 without *1000).
    """
    pos = {
        "600406": PositionState("600406", "国电南瑞", 25.00, 100.0, 1.0),
        "600900": PositionState("600900", "长江电力", 30.00, 100.0, 0.8),
        "601668": PositionState("601668", "中国建筑", 6.00, 500.0, 1.0),
    }
    d0 = calc_total_adj_mcap(pos)
    assert abs(d0 - 7900.0) < 1e-9
    return pos, d0


def test_section_2_4_worked_rebalance_and_wf_normalization():
    """Verify PDF Section 2.4 worked example to 6 decimal places."""
    pos, d0 = _mini_portfolio()
    assert abs(calc_index_point(pos, d0) - 1000.0) < 1e-9

    # Stock A rises 40% (25 -> 35): total adj mcap rises 7900 -> 8900, index = 1126.582278...
    pos["600406"].price = 35.00
    pt_before = calc_index_point(pos, d0)
    assert abs(pt_before - (8900.0 / 7900.0 * 1000.0)) < 1e-9
    assert round(pt_before, 2) == 1126.58

    # Rebalance back to 30% / 30% / 40%
    d_new, wfs, rec = apply_rebalance(
        pos,
        d0,
        {"600406": 30.0, "600900": 30.0, "601668": 40.0},
        effective_date="2026-12-14",
    )

    # Check exact WF_i values from PDF: [0.6429, 0.7500, 1.0000]
    assert abs(wfs["600406"] - (3.0 / 35.0) / (4.0 / 30.0)) < 1e-9
    assert round(wfs["600406"], 4) == 0.6429
    assert round(wfs["600900"], 4) == 0.7500
    assert round(wfs["601668"], 4) == 1.0000

    # Check new total adjusted mcap = 7500 and divisor ratio (6.657303 * 1000)
    assert abs(rec.mcap_after - 7500.0) < 1e-6
    assert abs((d_new / 1000.0) - 6.657303) < 1e-6

    # Index point must remain 100% seamless to 6+ decimals
    pt_after = calc_index_point(pos, d_new)
    assert abs(pt_after - pt_before) < 1e-9


def test_cash_dividend_price_vs_total_return():
    """Price index drops naturally on ex-div; TR index adjusts divisor to stay seamless."""
    pos_p, d_p = _mini_portfolio()
    pos_tr, d_tr = _mini_portfolio()
    pt_tr_before = calc_index_point(pos_tr, d_tr)

    # Stock B (长江电力) pays 1.00 yuan cash dividend
    new_dp, new_dtr, recs = apply_cash_dividend(pos_tr, d_p, d_tr, "600900", 1.00, "2026-12-15")
    pos_p["600900"].price = pos_tr["600900"].price

    # Price index divisor unchanged -> point drops naturally
    assert new_dp == d_p
    assert calc_index_point(pos_p, new_dp) < 1000.0

    # TR index divisor lowered -> point seamless at 1000.000000
    assert new_dtr < d_tr
    assert abs(calc_index_point(pos_tr, new_dtr) - pt_tr_before) < 1e-9
    assert len(recs) == 1 and recs[0].event_type == "CASH_DIVIDEND"


def test_bonus_split_and_rights_issue_continuity():
    """Bonus/split and rights issue must both preserve exact index point continuity."""
    pos, d0 = _mini_portfolio()
    pt0 = calc_index_point(pos, d0)

    # 10转10 (split_ratio = 1.0) on Stock A (25.00 -> 12.50, shares 100 -> 200)
    d1, rec1 = apply_bonus_or_split(pos, d0, "600406", 1.0, "2026-12-16", index_track="PRICE")
    assert rec1 is not None
    assert pos["600406"].price == 12.50
    assert pos["600406"].adj_shares == 200.0
    assert abs(calc_index_point(pos, d1) - pt0) < 1e-9

    # Rights issue: 10配3 (0.3) at 4.00 yuan on Stock C (6.00 yuan, 500 shares)
    d2, rec2 = apply_rights_issue(pos, d1, "601668", 0.3, 4.00, "2026-12-17", index_track="PRICE")
    assert rec2 is not None
    assert d2 > d1  # New capital raises mcap -> divisor scales up
    assert abs(calc_index_point(pos, d2) - pt0) < 1e-9


def test_share_change_5pct_threshold_and_quarterly_calendar():
    pos, d0 = _mini_portfolio()
    # +3% share change ignored outside regular review
    d_ign, rec_ign = apply_share_change(pos, d0, "600406", 103.0, "2026-12-18", is_regular_review=False)
    assert rec_ign is None and d_ign == d0

    # +10% share change triggers immediate adjustment with seamless point
    d_adj, rec_adj = apply_share_change(pos, d0, "600406", 110.0, "2026-12-18", is_regular_review=False)
    assert rec_adj is not None and d_adj > d0
    assert abs(calc_index_point(pos, d_adj) - 1000.0) < 1e-9

    # 2026-12 second Friday is 2026-12-11 -> next trading day 2026-12-14 triggers quarterly rebalance
    assert is_quarterly_rebalance_date("2026-12-14", "2026-12-11") is True
    assert is_quarterly_rebalance_date("2026-12-15", "2026-12-14") is False
    assert is_quarterly_rebalance_date("2026-11-16", "2026-11-13") is False


def test_parse_tencent_fh_content():
    p1 = parse_tencent_fh_content("10派4.75元")
    assert p1["cash_div"] == 0.475 and p1["bonus_ratio"] == 0.0 and p1["transfer_ratio"] == 0.0

    p2 = parse_tencent_fh_content("10送2转3派1.5元")
    assert p2["cash_div"] == 0.15 and p2["bonus_ratio"] == 0.2 and p2["transfer_ratio"] == 0.3
