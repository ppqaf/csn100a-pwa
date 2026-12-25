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
