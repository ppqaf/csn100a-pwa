"""Unit tests for 2.查股排雷 (6 factors + 4 fraud flags + WACC + 30Y bond spread + business logic)."""

from engine.fundamentals import (
    estimate_stock_wacc,
    evaluate_stock_safety,
    load_business_logic,
    resolve_business_logic,
)
from engine.weighting import load_constituents_config


def test_all_100_constituents_have_tailored_business_logic():
    cfg = load_constituents_config()
    profiles = load_business_logic()
    for c in cfg["constituents"]:
        b = resolve_business_logic(c, profiles)
        assert b["demand"] and len(b["demand"]) >= 12
        assert b["supply"] and len(b["supply"]) >= 12
        assert b["model"] and len(b["model"]) >= 12


def test_six_factors_perfect_company_and_30y_bond_spread():
    profiles = load_business_logic()
    c = {"code": "600406", "name": "国电南瑞", "sector": "S1", "sub_segment": "二次调度", "dividend_yield": 2.52}
    fin = {
        "ok": True,
        "report_label": "2026三季报",
        "source": "东财F10三大报表",
        "total_assets": 8e10,
        "total_liab": 3e10,
        "parent_equity": 5e10,
        "debt_ratio": 37.5,
        "monetary_funds": 1.6e10,
        "cash": 1.8e10,
        "interest_debt": 2e9,
        "has_debt_detail": True,
        "goodwill": 0.0,
        "has_goodwill": True,
        "has_full_balance": True,
        "receivables": 1e10,
        "receivables_yoy": 8.0,
        "inventory": 6e9,
        "inventory_yoy": 5.0,
        "other_rece": 5e8,
        "other_rece_yoy": 2.0,
        "prepayment": 6e8,
        "prepayment_yoy": 4.0,
        "cip": 1e9,
        "prev_cip": 9e8,
        "fixed_asset": 1.2e10,
        "revenue": 4e10,
        "revenue_yoy": 12.0,
        "opex_ratio": 14.0,
        "prev_opex_ratio": 14.5,
        "sga_ratio": 8.0,
        "prev_sga_ratio": 8.2,
        "rd_ratio": 6.0,
        "interest_expense": 5e7,
        "interest_income": 2e8,
        "net_profit": 5e9,
        "net_profit_yoy": 10.0,
        "deduct_profit": 4.8e9,
        "deduct_profit_yoy": 11.0,
        "ocf": 6e9,
        "capex": 1.5e9,
        "fcf": 4.5e9,
        "roic": 15.2,
        "roe": 16.0,
        "bvps": 6.5,
        "ttm_dps": 0.625,
        "payout_ratio": 62.5,
        "payout_year": "2025",
    }
    res = evaluate_stock_safety(c, fin, price=25.0, ann_vol_60d=22.0, cn10y=1.54, cn30y=1.95, business_profiles=profiles)
    assert res["score"] == 100
    assert res["pass_count"] == 6
    assert res["red_count"] == 0
    assert res["level"] == "safe"
    assert res["dividend_yield"] == 2.50  # 0.625 / 25 * 100
    assert res["payout_ratio"] == 62.5
    assert abs(res["spread_30y"] - 0.55) < 1e-6  # 2.50 - 1.95
    assert res["roic_spread"] > 0.3


def test_fraud_red_flag_immediate_veto_zero_score():
    profiles = load_business_logic()
    c = {"code": "999999", "name": "示例雷股", "sector": "S2", "sub_segment": "管网监测", "dividend_yield": 0.5}
    fin = {
        "ok": True,
        "total_assets": 1e10,
        "total_liab": 4e9,
        "parent_equity": 6e9,
        "debt_ratio": 40.0,
        "monetary_funds": 3.5e9,  # 35% of assets
        "cash": 3.5e9,
        "interest_debt": 2.5e9,  # 25% of assets -> 存贷双高!
        "has_debt_detail": True,
        "interest_expense": 2e8,
        "interest_income": 2e7,
        "goodwill": 0.0,
        "has_goodwill": True,
        "has_full_balance": True,
        "revenue": 5e9,
        "revenue_yoy": 10.0,
        "receivables": 1.2e9,
        "receivables_yoy": 40.0,  # > 1.5x rev_yoy & > 5% assets -> 应收暴增!
        "ocf": 1e9,
        "capex": 2e8,
        "fcf": 8e8,
        "opex_ratio": 12.0,
        "prev_opex_ratio": 12.0,
        "sga_ratio": 8.0,
        "prev_sga_ratio": 8.0,
        "net_profit": 5e8,
        "deduct_profit": 4.8e8,
        "deduct_profit_yoy": 5.0,
        "roic": 14.0,
    }
    res = evaluate_stock_safety(c, fin, price=10.0, ann_vol_60d=25.0, cn10y=1.54, cn30y=1.95, business_profiles=profiles)
    assert res["red_count"] >= 2
    assert res["score"] == 0
    assert res["level"] == "danger"
    assert "一票否决" in res["verdict_pill"]


def test_dynamic_wacc_estimator_bounds():
    w = estimate_stock_wacc(cn10y=1.54, ann_vol_60d=22.0, debt_ratio=35.0, pb=2.5)
    assert 4.0 <= w["wacc"] <= 12.0
    assert 0.65 <= w["beta"] <= 1.65


def test_anomaly_engine_clean_company_triggers_zero_alarms():
    from engine.fundamentals import detect_stock_anomalies

    c = {"code": "600941", "name": "中国移动", "pe_ttm": 16.0}
    fin = {
        "ok": True,
        "report_label": "2026三季报",
        "net_profit": 1.1e11,
        "prev_net_profit": 1.05e11,
        "net_profit_yoy": 4.8,
        "deduct_profit": 1.02e11,
        "deduct_profit_yoy": 5.1,
        "revenue_yoy": 3.2,
        "ocf": 1.8e11,
        "monetary_funds": 2.0e11,
        "short_debt": 2.0e10,
        "has_debt_detail": True,
        "gross_margin": 31.2,
        "prev_gross_margin": 30.8,
        "impairment_loss": 2e9,
        "parent_equity": 1.3e12,
        "annual_history": [
            {"year": "2025", "net_profit": 1.38e11, "deduct_profit": 1.25e11, "revenue": 1.04e12}
        ],
    }
    anoms = detect_stock_anomalies(c, fin, div_yield_live=4.5, payout_ratio=74.3, payout_year="2025")
    assert anoms == []


def test_anomaly_engine_catches_prior_loss_surge_illusion_and_traps_sorted():
    from engine.fundamentals import detect_stock_anomalies

    c = {"code": "999001", "name": "陷阱样本", "pe_ttm": 75.0}
    fin = {
        "ok": True,
        "report_label": "2026三季报",
        "net_profit": 2.0e8,
        "prev_net_profit": 4.0e7,
        "net_profit_yoy": 400.0,  # +400% surge while revenue barely moved
        "deduct_profit": -5.0e7,  # reported profit positive, core deduct negative!
        "deduct_profit_yoy": -120.0,
        "revenue_yoy": 4.0,
        "ocf": -1.5e8,  # negative operating cash flow despite positive net profit
        "monetary_funds": 2.0e8,
        "short_debt": 5.0e8,  # cash/short_debt = 0.40 -> critical cliff
        "has_debt_detail": True,
        "gross_margin": 18.0,
        "prev_gross_margin": 25.5,  # -7.5pct gross margin shock
        "impairment_loss": 8.0e7,  # 40% of net profit
        "parent_equity": 2.0e9,
        "annual_history": [
            {"year": "2025", "net_profit": -3.2e8, "deduct_profit": -3.8e8, "revenue": 1.5e9}
        ],
    }
    anoms = detect_stock_anomalies(c, fin, div_yield_live=1.2, payout_ratio=125.0, payout_year="2024")
    ids = [a["id"] for a in anoms]
    assert "annual_or_current_loss" in ids
    assert "profit_surge_distortion" in ids
    assert "non_recurring_gap" in ids
    assert "profit_cash_divergence" in ids
    assert "gross_margin_shock" in ids
    assert "impairment_shock" in ids
    assert "short_debt_cliff" in ids
    assert "dividend_overdraft" in ids
    assert "valuation_trap" in ids
    # Verify strict triage ordering: all critical come before warning/info
    ranks = [{"critical": 0, "warning": 1, "info": 2}[a["severity"]] for a in anoms]
    assert ranks == sorted(ranks)
    assert anoms[0]["severity"] == "critical"


def test_anomaly_engine_catches_low_pe_cycle_trap_and_fake_high_dividend():
    from engine.fundamentals import detect_stock_anomalies

    c = {"code": "999002", "name": "周期高息样本", "pe_ttm": 8.5}
    fin = {
        "ok": True,
        "report_label": "2026三季报",
        "net_profit": 2.0e9,
        "prev_net_profit": 3.0e9,
        "net_profit_yoy": -33.3,
        "deduct_profit": 1.9e9,
        "deduct_profit_yoy": -34.0,
        "revenue_yoy": -12.0,
        "ocf": 2.2e9,
        "monetary_funds": 5.0e9,
        "short_debt": 2.0e9,
        "has_debt_detail": True,
        "gross_margin": 20.0,
        "prev_gross_margin": 22.0,
        "impairment_loss": 1e7,
        "parent_equity": 3.0e10,
        "annual_history": [
            {"year": "2025", "net_profit": 4.0e9, "deduct_profit": 3.8e9, "revenue": 3.0e10}
        ],
    }
    anoms = detect_stock_anomalies(c, fin, div_yield_live=5.4, payout_ratio=55.0, payout_year="2025")
    ids = {a["id"] for a in anoms}
    assert "dividend_overdraft" in ids
    assert "valuation_trap" in ids


def test_utility_cash_cow_exempt_from_false_short_debt_cliff():
    from engine.fundamentals import detect_stock_anomalies

    c = {"code": "600900", "name": "长江电力", "pe_ttm": 22.0}
    fin = {
        "ok": True,
        "report_label": "2026三季报",
        "net_profit": 2.8e10,
        "prev_net_profit": 2.7e10,
        "net_profit_yoy": 3.7,
        "deduct_profit": 2.75e10,
        "deduct_profit_yoy": 3.5,
        "revenue_yoy": 2.1,
        "ocf": 4.8e10,  # massive steady hydropower operating cash flow
        "monetary_funds": 8.0e9,
        "short_debt": 3.5e10,  # cash/short_debt = 0.23, but (cash+ocf)/short_debt = 1.6x
        "has_debt_detail": True,
        "debt_ratio": 57.0,
        "gross_margin": 58.0,
        "prev_gross_margin": 57.5,
        "impairment_loss": 0.0,
        "parent_equity": 2.2e11,
        "annual_history": [
            {"year": "2025", "net_profit": 3.3e10, "deduct_profit": 3.25e10, "revenue": 8.4e10}
        ],
    }
    anoms = detect_stock_anomalies(c, fin, div_yield_live=3.24, payout_ratio=70.9, payout_year="2025")
    assert all(a["id"] != "short_debt_cliff" for a in anoms)


def test_classify_ownership_all_enterprise_types():
    from engine.fundamentals import classify_ownership

    assert classify_ownership("国务院国有资产监督管理委员会", "国网电力科学研究院有限公司")["type"] == "central_soe"
    assert classify_ownership("中国移动通信集团有限公司", "中国移动香港(BVI)有限公司")["label"] == "央企"
    assert classify_ownership("中国国家铁路集团有限公司")["type"] == "central_soe"
    assert classify_ownership("招商局集团有限公司")["type"] == "central_soe"

    local = classify_ownership("上海市国有资产监督管理委员会", "上海城建(集团)有限公司")
    assert local["type"] == "local_soe" and local["label"] == "国企"
    assert classify_ownership("佛山市顺德区国有资产监督管理局")["type"] == "local_soe"

    priv = classify_ownership("王卫", "深圳明德控股发展有限公司")
    assert priv["type"] == "private" and priv["label"] == "民企"
    assert classify_ownership("Gerald G Wong")["type"] == "private"

    pub = classify_ownership(None, "中兴新通讯有限公司")
    assert pub["type"] == "public" and pub["label"] == "无实控"
    assert "中兴新通讯有限公司" in pub["summary"]


def test_below_net_asset_pb_tagging():
    base_c = {
        "code": "601668",
        "name": "中国建筑",
        "sector": "S3",
        "sector_name": "建筑国央企",
        "sub_segment": "建筑央企",
        "pe_ttm": 6.8,
        "dividend_yield": 5.5,
    }
    fin_ok = {"ok": True, "bvps": 12.11}

    # Live quote PB < 1.0 -> 破净
    res_low = evaluate_stock_safety(base_c, fin_ok, price=4.90, ann_vol_60d=22.0, cn10y=1.8, cn30y=1.9, business_profiles={}, quote_pb=0.40)
    assert res_low["pb_ratio"] == 0.40
    assert res_low["bvps"] == 12.11
    assert res_low["is_below_net_asset"] is True

    # Boundary PB == 1.00 -> NOT 破净
    res_one = evaluate_stock_safety(base_c, fin_ok, price=12.11, ann_vol_60d=22.0, cn10y=1.8, cn30y=1.9, business_profiles={}, quote_pb=1.00)
    assert res_one["pb_ratio"] == 1.0
    assert res_one["is_below_net_asset"] is False

    # Fallback to price / bvps when quote_pb is None
    res_fb = evaluate_stock_safety(base_c, fin_ok, price=4.90, ann_vol_60d=22.0, cn10y=1.8, cn30y=1.9, business_profiles={}, quote_pb=None)
    assert res_fb["pb_ratio"] == 0.40
    assert res_fb["is_below_net_asset"] is True

    # Negative BVPS & no quote_pb -> never mislabeled as 破净
    res_neg = evaluate_stock_safety(base_c, {"ok": True, "bvps": -2.5}, price=5.0, ann_vol_60d=22.0, cn10y=1.8, cn30y=1.9, business_profiles={}, quote_pb=None)
    assert res_neg["pb_ratio"] is None
    assert res_neg["is_below_net_asset"] is False
