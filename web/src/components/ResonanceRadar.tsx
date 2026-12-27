import { useMemo, useState } from 'react';
import { Activity, AlertTriangle, ChevronDown, History, Radar } from 'lucide-react';
import type { FibAnalysis } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';
import { Collapsible } from './Motion';

interface ResonanceRadarProps {
  fib: FibAnalysis;
}

export function ResonanceRadar({ fib }: ResonanceRadarProps) {
  const [showLadder, setShowLadder] = useState(true);
  const [showHistory, setShowHistory] = useState(false);
  const [expandedLevel, setExpandedLevel] = useState<string | null>(null);

  const { swing, latest, history_events } = fib;
  const activeSignals = latest.signals;

  // Identify the Fibonacci level closest to current index level so the user sees what matters most immediately
  const nearestLevel = useMemo(() => {
    if (!swing.valid || swing.levels.length === 0) return null;
    const core = swing.levels.filter((lv) => lv.ratio > 0 && lv.ratio < 1);
    const pool = core.length > 0 ? core : swing.levels;
    return pool.reduce((best, cur) =>
      Math.abs(cur.distance_pct) < Math.abs(best.distance_pct) ? cur : best
    );
  }, [swing]);

  // Self-explaining 1-sentence human summary of the current resonance status
  const plainSummary = useMemo(() => {
    if (latest.muted) {
      return latest.mute_reason || '当前处于窄幅震荡区，自动共振预警已暂停';
    }
    if (activeSignals.length > 0) {
      return activeSignals[0].message;
    }
    if (swing.valid && nearestLevel) {
      const dirText = swing.direction === 'UP' ? '上涨波段回调中' : '下跌波段反弹观察中';
      const distAbs = Math.abs(nearestLevel.distance_pct);
      const posText =
        distAbs <= 1.2
          ? `正贴近 ${nearestLevel.label} ${nearestLevel.name}（${fmtNum(nearestLevel.price, 2)}）`
          : `最近关键位为 ${nearestLevel.label} ${nearestLevel.name}（${fmtNum(nearestLevel.price, 2)}，相距 ${fmtSigned(nearestLevel.distance_pct, 2, '%')}）`;
      return `${dirText}，${posText}；三大组合共振暂未同时满足。`;
    }
    return '正在持续跟踪波段与技术指标共振状态。';
  }, [latest, activeSignals, swing, nearestLevel]);

  return (
    <section className="panel" id="resonance-radar">
      <div className="radar-banner">
        <div className="radar-status-row">
          <Radar size={16} color="var(--gold)" />
          <h2 className="panel-title">共振雷达</h2>
          {latest.muted ? (
            <span className="status-badge neutral">震荡静默</span>
          ) : activeSignals.length > 0 ? (
            <span className={`status-badge ${activeSignals[0].severity}`}>
              {activeSignals[0].strength} · {activeSignals.length}条触发
            </span>
          ) : (
            <span className="status-badge ok">正常监控中</span>
          )}
        </div>
        <div style={{ display: 'flex', gap: 6 }}>
          {swing.valid && (
            <button
              type="button"
              id="btn-toggle-fib-ladder"
              className={`pill-btn ${showLadder ? 'active-gold' : ''}`}
              onClick={() => setShowLadder((v) => !v)}
              aria-expanded={showLadder}
            >
              关键点位 <ChevronDown size={12} className={`chevron-rot ${showLadder ? 'is-open' : ''}`} />
            </button>
          )}
          {history_events.length > 0 && (
            <button
              type="button"
              id="btn-toggle-alert-history"
              className={`pill-btn ${showHistory ? 'active' : ''}`}
              onClick={() => setShowHistory((v) => !v)}
              aria-expanded={showHistory}
            >
              <History size={12} /> 历史({history_events.length})
            </button>
          )}
        </div>
      </div>

      {/* Plain-language takeaway strip so user understands current market state in 2 seconds */}
      <div className={`radar-takeaway ${latest.muted ? 'is-muted' : activeSignals.length > 0 ? 'is-active' : ''}`}>
        {latest.muted && <AlertTriangle size={14} color="var(--gold)" style={{ flexShrink: 0, marginTop: 1 }} />}
        <span>{plainSummary}</span>
      </div>

      {activeSignals.length > 1 && (
        <div style={{ padding: '8px 12px 0', display: 'flex', flexDirection: 'column', gap: 6 }}>
          {activeSignals.slice(1).map((sig) => (
            <div key={`${sig.trade_date}-${sig.rule_id}`} className="alert-row">
              <div className="alert-row-top">
                <strong>{sig.rule_name}</strong>
                <span className={`status-badge ${sig.severity}`}>{sig.strength}</span>
              </div>
              <div className="alert-msg">{sig.message}</div>
            </div>
          ))}
        </div>
      )}

      {/* Three Quantified Combination Resonance Rules */}
      <div className="rules-grid">
        {latest.rules_status.map((rule) => (
          <div key={rule.rule_id} className={`rule-item ${rule.triggered ? 'is-triggered' : ''}`}>
            <div className="rule-head">
              <span className="rule-name">{rule.title}</span>
              <span className={`status-badge ${rule.severity}`}>{rule.strength}</span>
            </div>
            <div className="rule-formula">{rule.formula}</div>
            <div className="rule-detail num">{rule.detail}</div>
          </div>
        ))}
      </div>

      {/* Auto ZigZag Fibonacci 5-Level Distance Ladder (Smooth interruptible Collapsible) */}
      {swing.valid && (
        <Collapsible open={showLadder}>
          <div className="fib-ladder">
            <div className="fib-swing-caption">
              <span>
                <Activity size={12} style={{ verticalAlign: '-2px', marginRight: 4 }} />
                主波段：{swing.direction_label}（{swing.start_date} {fmtNum(swing.start_price)} →{' '}
                {swing.end_date} {fmtNum(swing.end_price)}）
              </span>
              <span className="num">振幅 {fmtNum(swing.amplitude_pct, 2)}%</span>
            </div>

            {swing.levels.map((lv) => {
              const isNearest = nearestLevel?.label === lv.label;
              const isExpanded = expandedLevel === lv.label;
              return (
                <div
                  key={lv.label}
                  className={`fib-row-wrap ${lv.label === '61.8%' ? 'is-golden' : ''} ${isNearest ? 'is-nearest' : ''}`}
                >
                  <button
                    type="button"
                    className="fib-row"
                    onClick={() => setExpandedLevel((prev) => (prev === lv.label ? null : lv.label))}
                    aria-expanded={isExpanded}
                  >
                    <span className="fib-ratio" style={{ color: lv.color }}>
                      {lv.label}
                    </span>
                    <span className="num" style={{ fontWeight: 700, textAlign: 'left' }}>
                      {fmtNum(lv.price, 2)}
                    </span>
                    <span className={`num ${dirClass(lv.distance_pct)}`} style={{ fontSize: 11, textAlign: 'right' }}>
                      {fmtSigned(lv.distance_pct, 2, '%')}
                    </span>
                    <span className="fib-label-inline">
                      <span>{lv.name}</span>
                      {isNearest && <span className="nearest-tag">当前附近</span>}
                    </span>
                    <span className="fib-chevron">
                      <ChevronDown size={13} className={`chevron-rot ${isExpanded ? 'is-open' : ''}`} />
                    </span>
                  </button>
                  <Collapsible open={isExpanded}>
                    <div className="fib-expanded-tip">{lv.tip}</div>
                  </Collapsible>
                </div>
              );
            })}
          </div>
        </Collapsible>
      )}

      {/* Historical Close-Confirmed Alert Log */}
      {history_events.length > 0 && (
        <Collapsible open={showHistory}>
          <div className="alert-history" id="alert-history-list">
            <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)' }}>
              历史收盘确认预警（近180交易日）
            </div>
            {history_events.slice(0, 12).map((ev) => (
              <div key={`${ev.trade_date}-${ev.rule_id}`} className="alert-row">
                <div className="alert-row-top">
                  <span className="num" style={{ fontWeight: 700 }}>
                    {ev.trade_date} · {ev.rule_name}
                  </span>
                  <span className={`status-badge ${ev.severity}`}>
                    {ev.strength} ({fmtNum(ev.index_point, 2)})
                  </span>
                </div>
                <div className="alert-msg">{ev.message}</div>
              </div>
            ))}
          </div>
        </Collapsible>
      )}

      <div className="disclaimer-note">
        注：共振信号严格按收盘确认，仅作量价结构参考，不构成买卖建议。点击任意斐波那契点位可展开/收起含义。
      </div>
    </section>
  );
}
