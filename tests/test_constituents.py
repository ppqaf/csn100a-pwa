"""Verify 100-stock CSN100A seed matches all audited metrics in PDF Section 1.1 & 1.2."""

from engine.weighting import (
    audit_portfolio_metrics,
    compute_scheme1_capped_weights,
    compute_scheme3_equal_weights,
    load_constituents_config,
    normalize_initial_weights,
)


def test_100_constituents_exact_pdf_audit():
    cfg = load_constituents_config()
    items = cfg["constituents"]
    assert len(items) == 100
    assert len({c["code"] for c in items}) == 100

    # Verify raw displayed weights sum to exact 100.00%
    raw_sum = round(sum(c["initial_weight"] for c in items), 4)
    assert raw_sum == 100.00

    # Sector counts: S1=25, S2=16, S3=12, S4=16, S5=12, S6=11, S7=8
    counts = {}
    for c in items:
        counts[c["sector"]] = counts.get(c["sector"], 0) + 1
    assert counts == {"S1": 25, "S2": 16, "S3": 12, "S4": 16, "S5": 12, "S6": 11, "S7": 8}

    # Board breakdown: 83 main board, 12 ChiNext, 5 STAR
    main_cnt = sum(1 for c in items if c["limit_pct"] == 10)
    chinext_cnt = sum(1 for c in items if c["board"] == "创业板")
    star_cnt = sum(1 for c in items if c["board"] == "科创板")
    assert main_cnt == 83
    assert chinext_cnt == 12
    assert star_cnt == 5

    weights = normalize_initial_weights(items)
    audit = audit_portfolio_metrics(items, weights)

    # Match PDF Section 1.1 & 1.2 audited figures
    assert audit["all_redlines_passed"] is True
    assert abs(audit["hhi"] - 126.41) <= 0.05
    assert abs(audit["effective_stocks"] - 79.11) <= 0.05
    assert abs(audit["weighted_dividend_yield"] - 2.72) <= 0.02
    assert abs(audit["weighted_purity"] - 83.26) <= 0.05
    assert abs(audit["harmonic_pe"] - 14.99) <= 0.05
    assert abs(audit["top5_weight"] - 11.96) <= 0.02
    assert abs(audit["top10_weight"] - 21.51) <= 0.02
    assert abs(audit["theoretical_daily_limit_pct"] - 11.40) <= 0.02


def test_scheme3_sector_quota_equal_weight():
    cfg = load_constituents_config()
    items = cfg["constituents"]
    ew = compute_scheme3_equal_weights(items)
    assert abs(sum(ew.values()) - 100.0) < 1e-6

    audit = audit_portfolio_metrics(items, ew)
    assert audit["all_redlines_passed"] is True
    assert abs(audit["effective_stocks"] - 98.54) <= 0.05
    assert abs(audit["weighted_dividend_yield"] - 2.63) <= 0.02
    assert abs(audit["harmonic_pe"] - 15.41) <= 0.05


def test_scheme1_iterative_capping_enforces_all_7_redlines():
    cfg = load_constituents_config()
    items = cfg["constituents"]
    # Simulate extreme mega-cap skew (e.g. China Mobile, Yangtze Power, CSCEC huge mcaps)
    mcaps = {c["code"]: 100.0 for c in items}
    mcaps["601668"] = 50000.0  # 中国建筑
    mcaps["600900"] = 90000.0  # 长江电力
    mcaps["600886"] = 40000.0  # 国投电力
    mcaps["600941"] = 95000.0  # 中国移动
    mcaps["300442"] = 50000.0  # 润泽科技 (S7)

    w = compute_scheme1_capped_weights(items, mcaps)
    assert abs(sum(w.values()) - 100.0) < 1e-4
    audit = audit_portfolio_metrics(items, w)
    assert audit["all_redlines_passed"] is True
    assert w["601668"] <= 3.0001
    assert w["300442"] <= 1.5001
    assert (w["600900"] + w["600886"]) <= 4.5501
