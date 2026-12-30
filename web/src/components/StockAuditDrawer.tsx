import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertOctagon,
  AlertTriangle,
  Briefcase,
  CheckCircle2,
  ChevronDown,
  ExternalLink,
  Info,
  Lightbulb,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  X,
  XCircle,
} from 'lucide-react';
import type { ConstituentItem, StockAuditDetail } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';
import { AnimatedNumber, Collapsible, usePrefersReducedMotion } from './Motion';

interface StockAuditDrawerProps {
  stock: ConstituentItem | null;
  audit: StockAuditDetail | null;
  onClose: () => void;
}

const SHEET_EXIT_MS = 220;

export function StockAuditDrawer({ stock, audit, onClose }: StockAuditDrawerProps) {
  const reducedMotion = usePrefersReducedMotion();

  // Keep last opened stock/audit mounted during smooth exit animation (interruptible!)
  const [renderedStock, setRenderedStock] = useState<ConstituentItem | null>(stock);
  const [renderedAudit, setRenderedAudit] = useState<StockAuditDetail | null>(audit);
  const [isOpen, setIsOpen] = useState<boolean>(false);

  const [simulateMode, setSimulateMode] = useState(false);
  const [factorOverrides, setFactorOverrides] = useState<Record<string, boolean>>({});
  const [fraudOverrides, setFraudOverrides] = useState<Record<string, boolean>>({});
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});
  const [showWaccBasis, setShowWaccBasis] = useState(false);
  const [showScanScope, setShowScanScope] = useState(false);

  // Direct-manipulation touch drag state (1:1 finger tracking on mobile bottom sheet)
  const [dragY, setDragY] = useState<number>(0);
  const [dragging, setDragging] = useState<boolean>(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const dragStartYRef = useRef<number | null>(null);
  const dragLastYRef = useRef<number>(0);
  const dragLastTimeRef = useRef<number>(0);
  const dragVelocityRef = useRef<number>(0);
  const dragFromBodyRef = useRef<boolean>(false);
  const closeTimerRef = useRef<number | null>(null);
  const openRafRef = useRef<number | null>(null);

  useEffect(() => {
    if (closeTimerRef.current) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    if (openRafRef.current) {
      cancelAnimationFrame(openRafRef.current);
      openRafRef.current = null;
    }

    if (stock) {
      setRenderedStock(stock);
      setRenderedAudit(audit);
      setDragY(0);
      setDragging(false);
      if (reducedMotion) {
        setIsOpen(true);
      } else {
        // Ensure browser paints initial off-screen frame before transitioning to open
        openRafRef.current = requestAnimationFrame(() => {
          openRafRef.current = requestAnimationFrame(() => {
            setIsOpen(true);
          });
        });
      }
    } else if (renderedStock) {
      setIsOpen(false);
      setDragging(false);
      if (reducedMotion) {
        setRenderedStock(null);
        setRenderedAudit(null);
        setDragY(0);
      } else {
        closeTimerRef.current = window.setTimeout(() => {
          setRenderedStock(null);
          setRenderedAudit(null);
          setDragY(0);
        }, SHEET_EXIT_MS);
      }
    }

    return () => {
      if (openRafRef.current) cancelAnimationFrame(openRafRef.current);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stock, audit, reducedMotion]);

  useEffect(() => {
    return () => {
      if (closeTimerRef.current) window.clearTimeout(closeTimerRef.current);
      if (openRafRef.current) cancelAnimationFrame(openRafRef.current);
    };
  }, []);

  // Reset overrides when switching stocks, and auto-expand critical/warning anomalies + failed checks
  useEffect(() => {
    if (!stock) return;
    setSimulateMode(false);
    setFactorOverrides({});
    setFraudOverrides({});
    setShowWaccBasis(false);
    setShowScanScope(false);
    if (audit) {
      const autoOpen: Record<string, boolean> = {};
      const anoms = audit.anomalies ?? [];
      const hasSevere = anoms.some((a) => a.severity === 'critical' || a.severity === 'warning');
      anoms.forEach((a) => {
        // Auto-expand critical & warning; expand info automatically if it's the only note
        if (a.severity !== 'info' || !hasSevere) {
          autoOpen[`a-${a.id}`] = true;
        }
      });
      audit.factors.forEach((f) => {
        if (!f.passed) autoOpen[`f-${f.id}`] = true;
      });
      audit.frauds.forEach((f) => {
        if (f.triggered) autoOpen[`r-${f.id}`] = true;
      });
      setExpandedIds(autoOpen);
    }
    if (bodyRef.current) {
      bodyRef.current.scrollTop = 0;
    }
  }, [stock?.code, audit]);

  // Lock background page scroll & close cleanly on ESC while open
  useEffect(() => {
    if (!renderedStock) return;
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
  }, [renderedStock, onClose]);

  const isMobileSheet = () => typeof window !== 'undefined' && window.innerWidth < 640;

  const beginDrag = useCallback((clientY: number, fromBody: boolean) => {
    if (!isMobileSheet()) return;
    if (fromBody && bodyRef.current && bodyRef.current.scrollTop > 1) return;
    dragStartYRef.current = clientY;
    dragLastYRef.current = clientY;
    dragLastTimeRef.current = performance.now();
    dragVelocityRef.current = 0;
    dragFromBodyRef.current = fromBody;
  }, []);

  const moveDrag = useCallback((clientY: number, preventDefault?: () => void) => {
    if (dragStartYRef.current === null) return;
    const rawDy = clientY - dragStartYRef.current;

    // If drag began inside scroll body and user scrolls upward, let native scrolling take over
    if (dragFromBodyRef.current && rawDy < 0 && !dragging) {
      dragStartYRef.current = null;
      return;
    }
    if (dragFromBodyRef.current && rawDy <= 6 && !dragging) {
      return;
    }

    const now = performance.now();
    const dt = Math.max(now - dragLastTimeRef.current, 1);
    dragVelocityRef.current = (clientY - dragLastYRef.current) / dt;
    dragLastYRef.current = clientY;
    dragLastTimeRef.current = now;

    if (!dragging) setDragging(true);
    if (rawDy > 0) {
      preventDefault?.();
      setDragY(rawDy);
    } else {
      // Subtle Apple rubber-band resistance when pulling upward
      const damped = -Math.min(18, Math.pow(-rawDy, 0.72) * 0.45);
      setDragY(damped);
    }
  }, [dragging]);

  const endDrag = useCallback(() => {
    if (dragStartYRef.current === null) return;
    dragStartYRef.current = null;
    if (!dragging) return;
    setDragging(false);

    if (dragY > 110 || (dragY > 36 && dragVelocityRef.current > 0.55)) {
      // Dismiss cleanly from current dragged position
      onClose();
    } else {
      // Spring smoothly back to rest
      setDragY(0);
    }
  }, [dragging, dragY, onClose]);

  const hasOverrides =
    Object.keys(factorOverrides).length > 0 || Object.keys(fraudOverrides).length > 0;

  const computed = useMemo(() => {
    if (!renderedAudit) return null;

    const effFactors = renderedAudit.factors.map((f) => ({
      ...f,
      effPassed: f.id in factorOverrides ? factorOverrides[f.id] : f.passed,
    }));
    const effFrauds = renderedAudit.frauds.map((f) => ({
      ...f,
      effTriggered: f.id in fraudOverrides ? fraudOverrides[f.id] : f.triggered,
    }));

    const rawScore = effFactors.reduce((acc, f) => acc + (f.effPassed ? f.weight : 0), 0);
    const passCount = effFactors.filter((f) => f.effPassed).length;
    const missed = effFactors.filter((f) => !f.effPassed).map((f) => f.title);
    const triggeredLabels = effFrauds.filter((f) => f.effTriggered).map((f) => f.label);
    const redCount = triggeredLabels.length;
    const sp = renderedAudit.roic_spread;

    let score = rawScore;
    let level: 'safe' | 'warning' | 'danger' = 'safe';
    let pill = '安全过关 · 质地扎实';
    let title = '基本面六要素达标且无造假红灯';
    let advice = renderedAudit.verdict_advice;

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
      advice = `得分 ${rawScore}/100，无造假红灯，但${renderedAudit.roic_source ?? '回报率'}与资金成本基本打平（差值 ${fmtSigned(sp, 1, '%')}），建议严守估值安全边际。`;
    } else {
      level = 'safe';
      pill = '安全过关 · 质地扎实';
      title = '基本面六要素达标且无造假红灯';
      const spStr = sp !== null ? `，赚钱效率跑赢资金成本 +${sp.toFixed(1)}%` : '';
      advice = `得分 ${rawScore}/100${spStr}，财报健康无红灯，具备长期跟踪与分批配置底气。`;
    }

    return { effFactors, effFrauds, score, passCount, redCount, level, pill, title, advice };
  }, [renderedAudit, factorOverrides, fraudOverrides]);

  const toggleExpand = (key: string) => {
    setExpandedIds((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  if (!renderedStock) return null;

  const dragProgress = Math.max(0, Math.min(1, dragY / 360));
  const backdropStyle = dragging
    ? { opacity: Math.max(0.18, 1 - dragProgress * 0.78), transition: 'none' }
    : undefined;
  const sheetStyle = dragging
    ? { transform: `translate3d(0, ${dragY}px, 0)`, transition: 'none' }
    : dragY !== 0 && isOpen
      ? { transform: 'translate3d(0, 0, 0)' }
      : undefined;

  return (
    <div
      className={`drawer-backdrop ${isOpen ? 'is-open' : 'is-closed'}`}
      style={backdropStyle}
      id="stock-audit-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="audit-drawer-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className={`audit-drawer ${isOpen ? 'is-open' : 'is-closed'} ${dragging ? 'is-dragging' : ''}`}
        style={sheetStyle}
        id="stock-audit-drawer"
      >
        {/* Mobile iOS Swipe Grabber + Sticky Drawer Header */}
        <div
          className="audit-drawer-head"
          onTouchStart={(e) => {
            if (e.touches[0]) beginDrag(e.touches[0].clientY, false);
          }}
          onTouchMove={(e) => {
            if (e.touches[0]) moveDrag(e.touches[0].clientY, () => e.preventDefault());
          }}
          onTouchEnd={endDrag}
          onTouchCancel={endDrag}
        >
          <div className="sheet-grabber-wrap" aria-hidden="true">
            <span className="sheet-grabber" />
          </div>
          <div className="audit-head-row">
            <div className="audit-head-left">
              <div className="audit-title-line">
                <h2 id="audit-drawer-title">{renderedStock.name}</h2>
                <span className="brand-code num">{renderedStock.code}</span>
                {(renderedAudit?.ownership_type ?? renderedStock.ownership_type) && (
                  <span
                    className={`own-badge is-${renderedAudit?.ownership_type ?? renderedStock.ownership_type}`}
                  >
                    {renderedAudit?.ownership_label ?? renderedStock.ownership_label}
                  </span>
                )}
                {(renderedAudit?.is_below_net_asset ?? renderedStock.is_below_net_asset) && (
                  <span
                    className="pb-badge"
                    id="audit-pb-badge"
                    title={
                      renderedAudit?.bvps
                        ? `市净率低于1倍 · 每股净资产 ¥${renderedAudit.bvps.toFixed(2)}`
                        : '市净率低于1倍（破净）'
                    }
                  >
                    破净
                    {(renderedAudit?.pb_ratio ?? renderedStock.pb_ratio) != null
                      ? ` ${fmtNum(renderedAudit?.pb_ratio ?? renderedStock.pb_ratio, 2)}x`
                      : ''}
                  </span>
                )}
                <span className="board-tag">
                  {renderedStock.sector} {renderedStock.sub_segment}
                </span>
              </div>
              <div className="audit-price-line num">
                <strong className={dirClass(renderedStock.change_pct)}>
                  {fmtNum(renderedStock.price, 2)}
                </strong>
                <span className={dirClass(renderedStock.change_pct)}>
                  {fmtSigned(renderedStock.change_pct, 2, '%')}
                </span>
                {(renderedAudit?.pb_ratio ?? renderedStock.pb_ratio) != null && (
                  <>
                    <span className="audit-meta-sep">·</span>
                    <span
                      className={
                        (renderedAudit?.is_below_net_asset ?? renderedStock.is_below_net_asset)
                          ? 'pb-meta-low'
                          : undefined
                      }
                      title={
                        renderedAudit?.bvps
                          ? `最新每股净资产 BVPS ¥${renderedAudit.bvps.toFixed(2)}`
                          : undefined
                      }
                    >
                      PB {fmtNum(renderedAudit?.pb_ratio ?? renderedStock.pb_ratio, 2)}x
                    </span>
                  </>
                )}
                <span className="audit-meta-sep">·</span>
                <span>权重 {fmtNum(renderedStock.current_weight, 2)}%</span>
                <span className="audit-meta-sep">·</span>
                <span>纯度 {renderedStock.purity}%</span>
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
        </div>

        <div
          ref={bodyRef}
          className="audit-drawer-body"
          onTouchStart={(e) => {
            if (e.touches[0]) beginDrag(e.touches[0].clientY, true);
          }}
          onTouchMove={(e) => {
            if (e.touches[0]) moveDrag(e.touches[0].clientY);
          }}
          onTouchEnd={endDrag}
          onTouchCancel={endDrag}
        >
          {!renderedAudit || !computed ? (
            <div className="empty-state">正在整理该标的最新财报排雷数据…</div>
          ) : (
            <>
              {/* 1. 1-Second Verdict Banner */}
              <div className={`audit-verdict-card is-${computed.level}`} id="audit-verdict-card">
                <div className="audit-verdict-top">
                  <div className="audit-verdict-badges">
                    <span key={computed.level} className="icon-morph">
                      {computed.level === 'safe' ? (
                        <ShieldCheck size={18} color="var(--ok)" />
                      ) : computed.level === 'danger' ? (
                        <AlertOctagon size={18} color="var(--danger)" />
                      ) : (
                        <ShieldAlert size={18} color="var(--gold)" />
                      )}
                    </span>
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
                    {hasOverrides && (
                      <span className="status-badge neutral chip-enter">已模拟微调</span>
                    )}
                  </div>
                  <div className="audit-score-box num">
                    <strong>
                      <AnimatedNumber
                        value={computed.score}
                        format={(n) => String(Math.round(n))}
                        duration={260}
                      />
                    </strong>
                    <span>/100</span>
                  </div>
                </div>
                <div className="audit-verdict-title">{computed.title}</div>
                <p className="audit-verdict-advice">{computed.advice}</p>
                <div className="audit-verdict-foot">
                  <span>
                    {renderedAudit.source} · {renderedAudit.report_label}（六要素 {computed.passCount}/6 · 红灯{' '}
                    {computed.redCount}/4）
                  </span>
                  <a
                    href={renderedAudit.f10_url}
                    target="_blank"
                    rel="noreferrer"
                    className="f10-link"
                  >
                    东财F10 <ExternalLink size={11} />
                  </a>
                </div>
              </div>

              {/* 1.5 Dark-Cockpit Anomaly Alerts (10-Dimension Scientific Triage for Beginners) */}
              {(() => {
                const anomalies = renderedAudit.anomalies ?? [];
                const scanDims = renderedAudit.anomaly_scan_dimensions ?? [];
                const critCnt = anomalies.filter((a) => a.severity === 'critical').length;
                const warnCnt = anomalies.filter((a) => a.severity === 'warning').length;
                const infoCnt = anomalies.filter((a) => a.severity === 'info').length;

                if (anomalies.length === 0) {
                  return (
                    <div className="anomaly-clear-wrap" id="audit-anomaly-section">
                      <button
                        type="button"
                        className="anomaly-clear-bar"
                        onClick={() => setShowScanScope((v) => !v)}
                        aria-expanded={showScanScope}
                      >
                        <div className="anomaly-clear-left">
                          <CheckCircle2 size={15} color="var(--ok)" />
                          <span>
                            <strong>异常提醒：未发现重大异常</strong>
                            <small> · 已通过{scanDims.length || 10}项财报与估值陷阱扫描</small>
                          </span>
                        </div>
                        <ChevronDown
                          size={13}
                          className={`chevron-rot ${showScanScope ? 'is-open' : ''}`}
                        />
                      </button>
                      {scanDims.length > 0 && (
                        <Collapsible open={showScanScope}>
                          <div className="anomaly-scope-box">
                            <div className="anomaly-scope-note">
                              系统已自动排查以下 {scanDims.length} 类财务小白最易踩坑的异常维度：
                            </div>
                            <div className="anomaly-scope-grid">
                              {scanDims.map((dim) => (
                                <span key={dim} className="anomaly-scope-chip">
                                  ✓ {dim}
                                </span>
                              ))}
                            </div>
                          </div>
                        </Collapsible>
                      )}
                    </div>
                  );
                }

                const triageSummary = [
                  critCnt > 0 ? `${critCnt}项高危` : '',
                  warnCnt > 0 ? `${warnCnt}项变动` : '',
                  infoCnt > 0 ? `${infoCnt}项提示` : '',
                ]
                  .filter(Boolean)
                  .join(' · ');

                return (
                  <div className="audit-section" id="audit-anomaly-section">
                    <div className="audit-section-head">
                      <h3
                        style={{
                          color:
                            critCnt > 0
                              ? 'var(--danger)'
                              : warnCnt > 0
                                ? 'var(--gold)'
                                : 'var(--accent)',
                        }}
                      >
                        {critCnt > 0 ? (
                          <AlertOctagon size={14} color="var(--danger)" />
                        ) : warnCnt > 0 ? (
                          <AlertTriangle size={14} color="var(--gold)" />
                        ) : (
                          <Info size={14} color="var(--accent)" />
                        )}
                        异常提醒
                        <span className="anomaly-triage-summary num">（{triageSummary}）</span>
                      </h3>
                      {scanDims.length > 0 && (
                        <button
                          type="button"
                          className="anomaly-scope-toggle"
                          onClick={() => setShowScanScope((v) => !v)}
                          aria-expanded={showScanScope}
                        >
                          {scanDims.length}项扫描口径
                          <ChevronDown
                            size={12}
                            className={`chevron-rot ${showScanScope ? 'is-open' : ''}`}
                          />
                        </button>
                      )}
                    </div>

                    {scanDims.length > 0 && (
                      <Collapsible open={showScanScope}>
                        <div className="anomaly-scope-box is-inline">
                          <div className="anomaly-scope-grid">
                            {scanDims.map((dim) => (
                              <span key={dim} className="anomaly-scope-chip">
                                {dim}
                              </span>
                            ))}
                          </div>
                        </div>
                      </Collapsible>
                    )}

                    <div className="anomaly-list">
                      {anomalies.map((a) => {
                        const key = `a-${a.id}`;
                        const open = Boolean(expandedIds[key]);
                        const badgeCls =
                          a.severity === 'critical'
                            ? 'danger'
                            : a.severity === 'warning'
                              ? 'warning'
                              : 'neutral';
                        return (
                          <div key={a.id} className={`anomaly-card is-${a.severity}`}>
                            <button
                              type="button"
                              className="anomaly-card-btn"
                              onClick={() => toggleExpand(key)}
                              aria-expanded={open}
                            >
                              <div className="anomaly-card-head">
                                <div className="anomaly-card-title">
                                  {a.severity === 'critical' ? (
                                    <AlertOctagon size={15} color="var(--danger)" />
                                  ) : a.severity === 'warning' ? (
                                    <AlertTriangle size={15} color="var(--gold)" />
                                  ) : (
                                    <Info size={15} color="var(--accent)" />
                                  )}
                                  <span>{a.title}</span>
                                </div>
                                <div className="check-item-right">
                                  <span className={`status-badge ${badgeCls}`}>
                                    {a.severity_label}
                                  </span>
                                  <ChevronDown
                                    size={13}
                                    className={`chevron-rot ${open ? 'is-open' : ''}`}
                                  />
                                </div>
                              </div>
                              <div className="anomaly-card-meta num">
                                <span className="anomaly-cat">{a.category}</span>
                                <span className="anomaly-metric">{a.metric}</span>
                              </div>
                            </button>
                            <Collapsible open={open}>
                              <div className="anomaly-card-body">
                                <p className="anomaly-evidence">{a.evidence}</p>
                                <div className="anomaly-tip">
                                  <Lightbulb size={13} className="anomaly-tip-icon" />
                                  <span>
                                    <strong>避坑建议：</strong>
                                    {a.action_tip}
                                  </span>
                                </div>
                              </div>
                            </Collapsible>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })()}

              {/* 2. Dividend Yield, Payout Ratio, Spread vs 30Y China Gov Bond & ROIC vs WACC */}
              <div className="audit-kpi-grid" id="audit-dividend-grid">
                <div className="audit-kpi-card">
                  <div className="kpi-label">个股股息率</div>
                  <div
                    className={`audit-kpi-val num ${
                      renderedAudit.dividend_yield >= renderedAudit.cn30y_yield
                        ? 'is-up'
                        : renderedAudit.dividend_yield <= 0
                          ? 'is-flat'
                          : ''
                    }`}
                  >
                    {fmtNum(renderedAudit.dividend_yield, 2)}%
                  </div>
                  <div className="kpi-sub num">
                    {renderedAudit.ttm_dps > 0
                      ? `近12月派息 ¥${fmtNum(renderedAudit.ttm_dps, 2)}`
                      : '按基期TTM口径'}
                  </div>
                </div>

                <div className="audit-kpi-card">
                  <div className="kpi-label">年度分红率</div>
                  <div className="audit-kpi-val num">
                    {renderedAudit.payout_ratio !== null
                      ? `${fmtNum(renderedAudit.payout_ratio, 1)}%`
                      : '--'}
                  </div>
                  <div className="kpi-sub">
                    {renderedAudit.payout_year
                      ? `${renderedAudit.payout_year}年现金分红占净利`
                      : '暂缺完整年度分红'}
                  </div>
                </div>

                <div className="audit-kpi-card">
                  <div className="kpi-label">较30Y中债利差</div>
                  <div
                    className={`audit-kpi-val num ${
                      renderedAudit.spread_30y > 0
                        ? 'is-up'
                        : renderedAudit.spread_30y < 0
                          ? 'is-down'
                          : ''
                    }`}
                  >
                    {fmtSigned(renderedAudit.spread_30y, 2, '%')}
                  </div>
                  <div className="kpi-sub num">
                    30Y国债 {fmtNum(renderedAudit.cn30y_yield, 2)}% · {renderedAudit.spread_label}
                  </div>
                </div>

                <button
                  type="button"
                  className={`audit-kpi-card is-clickable ${showWaccBasis ? 'is-expanded' : ''}`}
                  onClick={() => setShowWaccBasis((v) => !v)}
                  aria-expanded={showWaccBasis}
                >
                  <div className="kpi-label kpi-label-inline">
                    <span>赚钱效率 vs 成本</span>
                    <ChevronDown
                      size={12}
                      className={`chevron-rot ${showWaccBasis ? 'is-open' : ''}`}
                    />
                  </div>
                  <div
                    className={`audit-kpi-val num ${
                      renderedAudit.roic_spread !== null
                        ? renderedAudit.roic_spread >= 0.3
                          ? 'is-up'
                          : renderedAudit.roic_spread <= -0.3
                            ? 'is-down'
                            : ''
                        : ''
                    }`}
                  >
                    {renderedAudit.roic !== null ? `${fmtNum(renderedAudit.roic, 1)}%` : '--'}
                    <span className="audit-wacc-small"> / {fmtNum(renderedAudit.wacc, 1)}%</span>
                  </div>
                  <div className="kpi-sub num">
                    {renderedAudit.roic_spread !== null
                      ? `${renderedAudit.roic_source} 较成本 ${fmtSigned(renderedAudit.roic_spread, 1, '%')}`
                      : `估算资金成本 ${fmtNum(renderedAudit.wacc, 1)}%`}
                  </div>
                </button>
              </div>

              <Collapsible open={showWaccBasis} className="wacc-collapse">
                <div className="audit-wacc-note">{renderedAudit.wacc_basis}</div>
              </Collapsible>

              {/* 3. Core Supply/Demand & Business Logic */}
              <div className="audit-section" id="audit-business-logic">
                <div className="audit-section-head">
                  <h3>
                    <Briefcase size={14} color="var(--accent)" /> 核心供需与商业逻辑
                  </h3>
                  <span className="sub-hint">
                    {renderedStock.csi_l2} · PE {fmtNum(renderedStock.pe_ttm, 1)}x
                  </span>
                </div>
                <div className="biz-card">
                  {renderedAudit.ownership_summary && (
                    <div className="biz-row" id="audit-ownership-row">
                      <span className="biz-tag">实际控制</span>
                      <p>{renderedAudit.ownership_summary}</p>
                    </div>
                  )}
                  <div className="biz-row">
                    <span className="biz-tag">需求驱动</span>
                    <p>{renderedAudit.business.demand}</p>
                  </div>
                  <div className="biz-row">
                    <span className="biz-tag">供给壁垒</span>
                    <p>{renderedAudit.business.supply}</p>
                  </div>
                  <div className="biz-row">
                    <span className="biz-tag">商业闭环</span>
                    <p>{renderedAudit.business.model}</p>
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
                          <span className={`sim-check-slot ${simulateMode ? 'is-shown' : ''}`}>
                            <input
                              type="checkbox"
                              tabIndex={simulateMode ? 0 : -1}
                              checked={f.effTriggered}
                              onChange={(e) =>
                                setFraudOverrides((prev) => ({
                                  ...prev,
                                  [f.id]: e.target.checked,
                                }))
                              }
                              aria-label={`模拟切换 ${f.label}`}
                            />
                          </span>
                          <button
                            type="button"
                            className="check-item-btn"
                            onClick={() => toggleExpand(key)}
                            aria-expanded={open}
                          >
                            <div className="check-item-title">
                              <span key={String(f.effTriggered)} className="icon-morph">
                                {f.effTriggered ? (
                                  <XCircle size={15} color="var(--danger)" />
                                ) : (
                                  <CheckCircle2 size={15} color="var(--ok)" />
                                )}
                              </span>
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
                                {f.effTriggered
                                  ? '触发红灯'
                                  : f.status === 'info'
                                    ? '未披露'
                                    : '安全'}
                              </span>
                              <ChevronDown
                                size={13}
                                className={`chevron-rot ${open ? 'is-open' : ''}`}
                              />
                            </div>
                          </button>
                        </div>
                        <Collapsible open={open}>
                          <div className="check-item-reason">{f.reason}</div>
                        </Collapsible>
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
                          <span className={`sim-check-slot ${simulateMode ? 'is-shown' : ''}`}>
                            <input
                              type="checkbox"
                              tabIndex={simulateMode ? 0 : -1}
                              checked={f.effPassed}
                              onChange={(e) =>
                                setFactorOverrides((prev) => ({
                                  ...prev,
                                  [f.id]: e.target.checked,
                                }))
                              }
                              aria-label={`模拟切换 ${f.title}`}
                            />
                          </span>
                          <button
                            type="button"
                            className="check-item-btn"
                            onClick={() => toggleExpand(key)}
                            aria-expanded={open}
                          >
                            <div className="check-item-title">
                              <span key={String(f.effPassed)} className="icon-morph">
                                {f.effPassed ? (
                                  <CheckCircle2 size={15} color="var(--ok)" />
                                ) : (
                                  <XCircle size={15} color="var(--gold)" />
                                )}
                              </span>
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
                              <ChevronDown
                                size={13}
                                className={`chevron-rot ${open ? 'is-open' : ''}`}
                              />
                            </div>
                          </button>
                        </div>
                        <Collapsible open={open}>
                          <div className="check-item-reason">{f.reason}</div>
                        </Collapsible>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Footer: Subtle optional manual simulation toggle */}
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
                    className="pill-btn active-gold chip-enter"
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
