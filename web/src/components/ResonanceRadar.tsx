import { useState } from 'react';
import { Activity, AlertTriangle, ChevronDown, ChevronUp, History, Radar } from 'lucide-react';
import type { FibAnalysis } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface ResonanceRadarProps {
  fib: FibAnalysis;
}

export function ResonanceRadar({ fib }: ResonanceRadarProps) {
  const [showLadder, setShowLadder] = useState(true);
  const [showHistory, setShowHistory] = useState(false);

  const { swing, latest, history_events } = fib;
  const activeSignals = latest.signals;

  return (
    <section className="panel" id="resonance-radar">
      <div className="radar-banner">
        <div className="radar-status-row">
          <Radar size={16} color="var(--gold)" />
          <h2 className="panel-title">斐波那契共振雷达</h2>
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
          <button
            type="button"
            id="btn-toggle-fib-ladder"
            className={`pill-btn ${showLadder ? 'active-gold' : ''}`}
            onClick={() => setShowLadder((v) => !v)}
          >
            点位梯 {showLadder ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
          </button>
          <button
            type="button"
            id="btn-toggle-alert-history"
            className={`pill-btn ${showHistory ? 'active' : ''}`}
            onClick={() => setShowHistory((v) => !v)}
          >
            <History size={12} /> 历史({history_events.length})
          </button>
        </div>
      </div>

      {latest.muted && latest.mute_reason && (
        <div
          style={{
            padding: '8px 12px',
            fontSize: 12,
            color: 'var(--text-secondary)',
            background: 'var(--bg-elevated)',
            borderBottom: '1px solid var(--border-subtle)',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
          }}
        >
          <AlertTriangle size={14} color="var(--gold)" />
          <span>{latest.mute_reason}</span>
        </div>
      )}

      {activeSignals.length > 0 && (
        <div style={{ padding: '8px 12px 0', display: 'flex', flexDirection: 'column', gap: 6 }}>
          {activeSignals.map((sig) => (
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
          <div key={rule.rule_id} className="rule-item">
            <div className="rule-head">
              <span className="rule-name">{rule.title}</span>
              <span className={`status-badge ${rule.severity}`}>{rule.strength}</span>
            </div>
            <div className="rule-formula">{rule.formula}</div>
            <div className="rule-detail num">{rule.detail}</div>
          </div>
        ))}
      </div>

      {/* Auto ZigZag Fibonacci 5-Level Distance Ladder */}
      {showLadder && swing.valid && (
        <div className="fib-ladder">
          <div className="fib-swing-caption">
            <span>
              <Activity size={12} style={{ verticalAlign: '-2px', marginRight: 4 }} />
              自动主波段：{swing.direction_label}（{swing.start_date} {fmtNum(swing.start_price)} →{' '}
              {swing.end_date} {fmtNum(swing.end_price)}）
            </span>
            <span className="num">振幅 {fmtNum(swing.amplitude_pct, 2)}%</span>
          </div>

          {swing.levels.map((lv) => (
            <div
              key={lv.label}
              className={`fib-row ${lv.label === '61.8%' ? 'is-golden' : ''}`}
              title={lv.tip}
            >
              <span className="fib-ratio" style={{ color: lv.color }}>
                {lv.label}
              </span>
              <span className="num" style={{ fontWeight: 700 }}>
                {fmtNum(lv.price, 2)}
              </span>
              <span className={`num ${dirClass(lv.distance_pct)}`} style={{ fontSize: 11 }}>
                {fmtSigned(lv.distance_pct, 2, '%')}
              </span>
              <span className="fib-tip">{lv.tip}</span>
            </div>
          ))}
        </div>
      )}

      {/* Historical Close-Confirmed Alert Log */}
      {showHistory && (
        <div className="alert-history" id="alert-history-list">
          <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-secondary)' }}>
            历史收盘确认预警记录（近180交易日）
          </div>
          {history_events.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--text-muted)', padding: '6px 0' }}>
              近180个交易日暂无触发共振预警信号。
            </div>
          ) : (
            history_events.slice(0, 12).map((ev) => (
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
            ))
          )}
        </div>
      )}

      <div className="disclaimer-note">
        注：全部斐波那契与指标共振提示仅用于结构化监测市场量价状态（严格按15:00收盘确认），不构成单独买卖指令或投资建议。
      </div>
    </section>
  );
}
