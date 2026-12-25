import { useEffect, useMemo, useState } from 'react';
import {
  AlertOctagon,
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  X,
  XCircle,
} from 'lucide-react';
import type { ConstituentItem, StockAuditDetail } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface StockAuditDrawerProps {
  stock: ConstituentItem;
  audit: StockAuditDetail | null;
  onClose: () => void;
}

export function StockAuditDrawer({ stock, audit, onClose }: StockAuditDrawerProps) {
  const [simulateMode, setSimulateMode] = useState(false);
  const [factorOverrides, setFactorOverrides] = useState<Record<string, boolean>>({});
  const [fraudOverrides, setFraudOverrides] = useState<Record<string, boolean>>({});
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [showWaccBasis, setShowWaccBasis] = useState(false);

  // Reset overrides when switching stocks, and auto-expand any failed factors or triggered red flags
  useEffect(() => {
    setSimulateMode(false);
    setFactorOverrides({});
    setFraudOverrides({});
    setShowWaccBasis(false);
    if (audit) {
      const autoOpen: Record<string, boolean> = {};
      audit.factors.forEach((f) => {
        if (!f.passed) autoOpen[`f-${f.id}`] = true;
      });
      audit.frauds.forEach((f) => {
        if (f.triggered) autoOpen[`r-${f.id}`] = true;
      });
      setExpandedIds(autoOpen);
    }
  }, [stock.code, audit]);

  // Lock background page scroll & close cleanly on ESC
  useEffect(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [onClose]);

  const hasOverrides =
    Object.keys(factorOverrides).length > 0 || Object.keys(fraudOverrides).length > 0;

  // Live recalculated verdict (matches system verdict 1:1 unless user simulates overrides)
  const computed = useMemo(() => {
    if (!audit) return null;

    const effFactors = audit.factors.map((f) => ({
      ...f,
      effPassed: f.id in factorOverrides ? factorOverrides[f.id] : f.passed,
    }));
    const effFrauds = audit.frauds.map((f) => ({
      ...f,
      effTriggered: f.id in fraudOverrides ? fraudOverrides[f.id] : f.triggered,
    }));

    const rawScore = effFactors.reduce((acc, f) => acc + (f.effPassed ? f.weight : 0), 0);
    const passCount = effFactors.filter((f) => f.effPassed).length;
    const missed = effFactors.filter((f) => !f.effPassed).map((f) => f.title);
    const triggeredLabels = effFrauds.filter((f) => f.effTriggered).map((f) => f.label);
    const redCount = triggeredLabels.length;
    const sp = audit.roic_spread;

    let score = rawScore;
    let level: 'safe' | 'warning' | 'danger' = 'safe';
    let pill = '安全过关 · 质地扎实';
    let title = '基本面六要素达标且无造假红灯';
    let advice = audit.verdict_advice;

    if (redCount > 0) {
      score = 0;
      level = 'danger';
      pill = '触发红灯 · 一票否决';
      title = '存在财务排雷红灯，严禁向下补仓';
      advice = `触发红灯（${triggeredLabels.join('、')}）。无论跌多便宜都应先核实公告与财报细节，绝不盲目抄底。`;
    } else if (rawScore < 70 || (sp !== null && sp <= -0.3)) {
      level = 'warning';
      pill = '体检偏弱 · 谨慎看待';
      title = '基本面或赚钱效率未过安全线';
      const missStr = missed.length ? `（未达标：${missed.join('、')}）` : '';
      const spStr = sp !== null && sp <= -0.3 ? '，且赚钱效率跑输资金成本' : '';
      advice = `得分 ${rawScore}/100${missStr}${spStr}。这类标的宜结合行业周期与趋势观察，不宜越跌越补。`;
    } else if (sp !== null && sp < 0.3) {
      level = 'warning';
      pill = '基本面尚可 · 回报打平';
      title = '财报稳健但赚钱效率仅与成本打平';
      advice = `得分 ${rawScore}/100，无造假红灯，但${audit.roic_source ?? '回报率'}与资金成本基本打平（差值 ${fmtSigned(sp, 1, '%')}），建议严守估值安全边际。`;
    } else {
      level = 'safe';
      pill = '安全过关 · 质地扎实';
      title = '基本面六要素达标且无造假红灯';
      const spStr = sp !== null ? `，赚钱效率跑赢资金成本 +${sp.toFixed(1)}%` : '';
      advice = `得分 ${rawScore}/100${spStr}，财报健康无红灯，具备长期跟踪与分批配置底气。`;
    }

    return { effFactors, effFrauds, score, passCount, redCount, level, pill, title, advice };
  }, [audit, factorOverrides, fraudOverrides]);

  const toggleExpand = (key: string) => {
    setExpandedIds((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div
      className="drawer-backdrop"
      id="stock-audit-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="audit-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="audit-drawer" id="stock-audit-drawer">
        {/* Sticky Drawer Header */}
        <div className="audit-drawer-head">
          <div className="audit-head-left">
            <div className="audit-title-line">
              <h2 id="audit-drawer-title">{stock.name}</h2>
              <span className="brand-code num">{stock.code}</span>
              <span className="board-tag">
                {stock.sector} {stock.sub_segment}
              </span>
            </div>
            <div className="audit-price-line num">
              <strong className={dirClass(stock.change_pct)}>{fmtNum(stock.price, 2)}</strong>
              <span className={dirClass(stock.change_pct)}>{fmtSigned(stock.change_pct, 2, '%')}</span>
              <span className="audit-meta-sep">·</span>
              <span>权重 {fmtNum(stock.current_weight, 2)}%</span>
              <span className="audit-meta-sep">·</span>
              <span>纯度 {stock.purity}%</span>
            </div>
          </div>
          <button
            type="button"
            id="btn-close-audit-drawer"
            className="icon-btn"
            onClick={onClose}
            aria-label="关闭体检面板"
          >
            <X size={16} />
          </button>
        </div>

        <div className="audit-drawer-body">
          {!audit || !computed ? (
            <div className="empty-state">正在整理该标的最新财报排雷数据…</div>
          ) : (
            <>
              {/* 1. 1-Second Verdict Banner */}
              <div className={`audit-verdict-card is-${computed.level}`} id="audit-verdict-card">
                <div className="audit-verdict-top">
                  <div className="audit-verdict-badges">
                    {computed.level === 'safe' ? (
                      <ShieldCheck size={18} color="var(--ok)" />
                    ) : computed.level === 'danger' ? (
                      <AlertOctagon size={18} color="var(--danger)" />
                    ) : (
                      <ShieldAlert size={18} color="var(--gold)" />
                    )}
                    <span
                      className={`status-badge ${
                        computed.level === 'safe'
                          ? 'ok'
                          : computed.level === 'danger'
                            ? 'danger'
                            : 'warning'
                      }`}
                    >
                      {computed.pill}
                    </span>
                    {hasOverrides && <span className="status-badge neutral">已模拟微调</span>}
                  </div>
                  <div className="audit-score-box num">
                    <strong>{computed.score}</strong>
                    <span>/100</span>
                  </div>
                </div>
                <div className="audit-verdict-title">{computed.title}</div>
                <p className="audit-verdict-advice">{computed.advice}</p>
                <div className="audit-verdict-foot">
                  <span>
                    {audit.source} · {audit.report_label}（六要素 {computed.passCount}/6 · 红灯{' '}
                    {computed.redCount}/4）
                  </span>
                  <a
                    href={audit.f10_url}
                    target="_blank"
                    rel="noreferrer"
                    className="f10-link"
                  >
                    东财F10 <ExternalLink size={11} />
                  </a>
                </div>
              </div>

              {/* 2. Dividend Yield, Payout Ratio, Spread vs 30Y China Gov Bond & ROIC vs WACC */}
              <div className="audit-kpi-grid" id="audit-dividend-grid">
                <div className="audit-kpi-card">
                  <div className="kpi-label">个股股息率</div>
                  <div
                    className={`audit-kpi-val num ${
                      audit.dividend_yield >= audit.cn30y_yield
                        ? 'is-up'
                        : audit.dividend_yield <= 0
                          ? 'is-flat'
                          : ''
                    }`}
                  >
                    {fmtNum(audit.dividend_yield, 2)}%
                  </div>
                  <div className="kpi-sub num">
                    {audit.ttm_dps > 0 ? `近12月派息 ¥${fmtNum(audit.ttm_dps, 2)}` : '按基期TTM口径'}
                  </div>
                </div>

                <div className="audit-kpi-card">
                  <div className="kpi-label">年度分红率</div>
                  <div className="audit-kpi-val num">
                    {audit.payout_ratio !== null ? `${fmtNum(audit.payout_ratio, 1)}%` : '--'}
                  </div>
                  <div className="kpi-sub">
                    {audit.payout_year ? `${audit.payout_year}年现金分红占净利` : '暂缺完整年度分红'}
                  </div>
                </div>

                <div className="audit-kpi-card">
                  <div className="kpi-label">较30Y中债利差</div>
                  <div
                    className={`audit-kpi-val num ${
                      audit.spread_30y > 0 ? 'is-up' : audit.spread_30y < 0 ? 'is-down' : ''
                    }`}
                  >
                    {fmtSigned(audit.spread_30y, 2, '%')}
                  </div>
                  <div className="kpi-sub num">
                    30Y国债 {fmtNum(audit.cn30y_yield, 2)}% · {audit.spread_label}
                  </div>
                </div>

                <button
                  type="button"
                  className="audit-kpi-card is-clickable"
                  onClick={() => setShowWaccBasis((v) => !v)}
                  aria-expanded={showWaccBasis}
                >
                  <div className="kpi-label">
                    赚钱效率 vs 成本 {showWaccBasis ? '▴' : '▾'}
                  </div>
                  <div
                    className={`audit-kpi-val num ${
                      audit.roic_spread !== null
                        ? audit.roic_spread >= 0.3
                          ? 'is-up'
                          : audit.roic_spread <= -0.3
                            ? 'is-down'
                            : ''
                        : ''
                    }`}
                  >
                    {audit.roic !== null ? `${fmtNum(audit.roic, 1)}%` : '--'}
                    <span className="audit-wacc-small"> / {fmtNum(audit.wacc, 1)}%</span>
                  </div>
                  <div className="kpi-sub num">
                    {audit.roic_spread !== null
                      ? `${audit.roic_source} 较成本 ${fmtSigned(audit.roic_spread, 1, '%')}`
                      : `估算资金成本 ${fmtNum(audit.wacc, 1)}%`}
                  </div>
                </button>
              </div>

              {showWaccBasis && <div className="audit-wacc-note">{audit.wacc_basis}</div>}

              {/* 3. Core Supply/Demand & Business Logic */}
              <div className="audit-section" id="audit-business-logic">
                <div className="audit-section-head">
                  <h3>
                    <Briefcase size={14} color="var(--accent)" /> 核心供需与商业逻辑
                  </h3>
                  <span className="sub-hint">
                    {stock.csi_l2} · PE {fmtNum(stock.pe_ttm, 1)}x
                  </span>
                </div>
                <div className="biz-card">
                  <div className="biz-row">
                    <span className="biz-tag">需求驱动</span>
                    <p>{audit.business.demand}</p>
                  </div>
                  <div className="biz-row">
                    <span className="biz-tag">供给壁垒</span>
                    <p>{audit.business.supply}</p>
                  </div>
                  <div className="biz-row">
                    <span className="biz-tag">商业闭环</span>
                    <p>{audit.business.model}</p>
                  </div>
                </div>
              </div>

              {/* 4. Four Fraud Red Flags (一票否决) */}
              <div className="audit-section" id="audit-fraud-section">
                <div className="audit-section-head">
                  <h3 style={{ color: computed.redCount > 0 ? 'var(--danger)' : undefined }}>
                    <AlertOctagon size={14} color="var(--danger)" /> 造假排雷四红灯
                  </h3>
                  <span className="sub-hint">中任意一条一票否决 · 点任意项看明细</span>
                </div>
                <div className="check-list">
                  {computed.effFrauds.map((f) => {
                    const key = `r-${f.id}`;
                    const open = Boolean(expandedIds[key]);
                    return (
                      <div
                        key={f.id}
                        className={`check-item ${f.effTriggered ? 'is-danger' : ''}`}
                      >
                        <div className="check-item-row">
                          {simulateMode && (
                            <input
                              type="checkbox"
                              checked={f.effTriggered}
                              onChange={(e) =>
                                setFraudOverrides((prev) => ({ ...prev, [f.id]: e.target.checked }))
                              }
                              aria-label={`模拟切换 ${f.label}`}
                            />
                          )}
                          <button
                            type="button"
                            className="check-item-btn"
                            onClick={() => toggleExpand(key)}
                            aria-expanded={open}
                          >
                            <div className="check-item-title">
                              {f.effTriggered ? (
                                <XCircle size={15} color="var(--danger)" />
                              ) : (
                                <CheckCircle2 size={15} color="var(--ok)" />
                              )}
                              <span>{f.title}</span>
                            </div>
                            <div className="check-item-right">
                              <span
                                className={`status-badge ${
                                  f.effTriggered
                                    ? 'danger'
                                    : f.status === 'info'
                                      ? 'neutral'
                                      : 'ok'
                                }`}
                              >
                                {f.effTriggered ? '触发红灯' : f.status === 'info' ? '未披露' : '安全'}
                              </span>
                              {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                            </div>
                          </button>
                        </div>
                        {open && <div className="check-item-reason">{f.reason}</div>}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* 5. Six Fundamental Factors */}
              <div className="audit-section" id="audit-factors-section">
                <div className="audit-section-head">
                  <h3>
                    <ShieldCheck size={14} color="var(--ok)" /> 基本面六要素体检
                  </h3>
                  <span className="sub-hint">满100分 · 70分以上过关</span>
                </div>
                <div className="check-list">
                  {computed.effFactors.map((f) => {
                    const key = `f-${f.id}`;
                    const open = Boolean(expandedIds[key]);
                    return (
                      <div
                        key={f.id}
                        className={`check-item ${!f.effPassed ? 'is-warn' : ''}`}
                      >
                        <div className="check-item-row">
                          {simulateMode && (
                            <input
                              type="checkbox"
                              checked={f.effPassed}
                              onChange={(e) =>
                                setFactorOverrides((prev) => ({
                                  ...prev,
                                  [f.id]: e.target.checked,
                                }))
                              }
                              aria-label={`模拟切换 ${f.title}`}
                            />
                          )}
                          <button
                            type="button"
                            className="check-item-btn"
                            onClick={() => toggleExpand(key)}
                            aria-expanded={open}
                          >
                            <div className="check-item-title">
                              {f.effPassed ? (
                                <CheckCircle2 size={15} color="var(--ok)" />
                              ) : (
                                <XCircle size={15} color="var(--gold)" />
                              )}
                              <span>
                                {f.title}
                                <small className="check-rule-sub">（{f.short_rule}）</small>
                              </span>
                            </div>
                            <div className="check-item-right">
                              <span
                                className={`status-badge ${
                                  f.effPassed ? 'ok' : f.status === 'info' ? 'neutral' : 'warning'
                                }`}
                              >
                                {f.badge}
                              </span>
                              {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                            </div>
                          </button>
                        </div>
                        {open && <div className="check-item-reason">{f.reason}</div>}
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Footer: Subtle optional manual simulation toggle (hidden complexity unless user wants it) */}
              <div className="audit-drawer-footer">
                <button
                  type="button"
                  id="btn-toggle-simulate"
                  className={`pill-btn ${simulateMode ? 'active' : ''}`}
                  onClick={() => setSimulateMode((v) => !v)}
                >
                  <SlidersHorizontal size={12} /> {simulateMode ? '退出模拟纠正' : '手动模拟纠正'}
                </button>
                {hasOverrides && (
                  <button
                    type="button"
                    id="btn-restore-audit"
                    className="pill-btn active-gold"
                    onClick={() => {
                      setFactorOverrides({});
                      setFraudOverrides({});
                    }}
                  >
                    <RotateCcw size={12} /> 恢复系统判断
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
