import { useMemo, useState } from 'react';
import { BookOpen, CheckCircle2, ChevronDown, ShieldCheck, Smartphone, XCircle } from 'lucide-react';
import type { SummaryPayload, TrackKey } from '../types';
import { dirClass, fmtNum, fmtSigned, fmtUtcToBeijing } from '../utils/format';
import { isStandalonePwa, ledgerTrackLabel } from '../utils/prefs';
import { Collapsible } from './Motion';

interface RiskLedgerPanelProps {
  summary: SummaryPayload;
  activeTrack: TrackKey;
  onSelectTrack: (track: TrackKey) => void;
}

const EVENT_TYPE_LABELS: Record<string, string> = {
  BASE_INIT: '基日初始化',
  CASH_DIVIDEND: '现金分红除息',
  BONUS_SPLIT: '送股/转增除权',
  RIGHTS_ISSUE: '配股除权',
  SHARE_CHANGE: '股本变动(≥5%)',
  QUARTERLY_REBALANCE: '季度定期再平衡',
  SPECIAL_REBALANCE: '偏离特别再平衡',
};

export function RiskLedgerPanel({ summary, activeTrack, onSelectTrack }: RiskLedgerPanelProps) {
  const { risk_audit: audit, divisor_ledger: ledger, tracks } = summary;
  const standalone = useMemo(() => isStandalonePwa(), []);
  // If user already installed PWA to iPhone Home Screen, keep install steps collapsed by default
  const [showInstallGuide, setShowInstallGuide] = useState(!standalone);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Portfolio Institutional Health KPIs */}
      <section className="panel" id="risk-health-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <ShieldCheck size={16} color="var(--ok)" />
            七道风控红线体检
          </h2>
          <span className={`status-badge ${audit.all_redlines_passed ? 'ok' : 'danger'}`}>
            {audit.all_redlines_passed ? '7/7 全部合规' : '存在红线提醒'}
          </span>
        </div>

        <div className="kpi-grid">
          <div className="kpi-box">
            <div className="kpi-label">组合分散度</div>
            <div className="kpi-value num">{fmtNum(audit.effective_stocks, 1)}只</div>
            <div className="kpi-sub num">等效独立持股（越近100越分散）</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">组合股息率</div>
            <div className="kpi-value num is-up">{fmtNum(audit.weighted_dividend_yield, 2)}%</div>
            <div className="kpi-sub num">组合估值 PE {fmtNum(audit.harmonic_pe, 1)} 倍</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">业务纯度</div>
            <div className="kpi-value num">{fmtNum(audit.weighted_purity, 1)}%</div>
            <div className="kpi-sub num">单日理论涨跌极限 ±{fmtNum(audit.theoretical_daily_limit_pct, 1)}%</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">赛道权重偏离</div>
            <div className="kpi-value num">{fmtNum(audit.max_sector_drift, 2)}%</div>
            <div className="kpi-sub">
              {audit.needs_special_rebalance ? '超过±1%，将自动触发再平衡' : '在 ±1% 稳健区间内运行'}
            </div>
          </div>
        </div>

        <div className="redline-list">
          {audit.redlines.map((r) => (
            <div key={r.id} className={`redline-row ${r.passed ? '' : 'is-failed'}`}>
              <div className="redline-info">
                <span className="redline-title">{r.name}</span>
                <span className="redline-sub">
                  要求 {r.limit} · {r.detail}
                </span>
              </div>
              <div className="redline-right">
                <strong className="num" style={{ fontSize: 13 }}>
                  {r.actual}
                </strong>
                {r.passed ? (
                  <CheckCircle2 size={16} color="var(--ok)" />
                ) : (
                  <XCircle size={16} color="var(--danger)" />
                )}
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Scheme 1 vs Scheme 3 Performance Comparison (Click any row to switch active track) */}
      <section className="panel" id="scheme-compare-panel">
        <div className="panel-header">
          <h2 className="panel-title">编制方案收益对照</h2>
          <span className="sub-hint">点击任意行切换看盘轨线</span>
        </div>
        <div className="table-scroll">
          <table className="stock-table">
            <thead>
              <tr>
                <th>轨线方案</th>
                <th>最新点位</th>
                <th>今日</th>
                <th>近20日</th>
                <th>今年来</th>
                <th>近1年</th>
              </tr>
            </thead>
            <tbody>
              {(
                [
                  { key: 'price', label: '方案一 · 价格指数', sub: '不含分红再投资，日常看盘基准' },
                  { key: 'tr', label: '方案一 · 全收益', sub: '含现金分红再投资，真实复利收益' },
                  { key: 'ew', label: '方案三 · 赛道等权', sub: '各赛道内个股等权，风格对照基准' },
                ] as const
              ).map((row) => {
                const t = tracks[row.key];
                const isActive = activeTrack === row.key;
                return (
                  <tr
                    key={row.key}
                    className={`clickable-row ${isActive ? 'is-active-row' : ''}`}
                    onClick={() => onSelectTrack(row.key)}
                  >
                    <td>
                      <div className="stock-name-cell">
                        <span className="stock-name">
                          {row.label}{' '}
                          {isActive && <span className="board-tag chip-enter">当前</span>}
                        </span>
                        <span className="stock-sub">{row.sub}</span>
                      </div>
                    </td>
                    <td className="num" style={{ fontWeight: 700 }}>{fmtNum(t.close, 2)}</td>
                    <td className={`num ${dirClass(t.change_pct)}`}>{fmtSigned(t.change_pct, 2, '%')}</td>
                    <td className={`num ${dirClass(t.ret_20d)}`}>{fmtSigned(t.ret_20d, 2, '%')}</td>
                    <td className={`num ${dirClass(t.ret_ytd)}`}>{fmtSigned(t.ret_ytd, 2, '%')}</td>
                    <td className={`num ${dirClass(t.ret_250d)}`}>{fmtSigned(t.ret_250d, 2, '%')}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Divisor Ledger Audit Log */}
      <section className="panel" id="divisor-ledger-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <BookOpen size={15} color="var(--accent)" />
            除数修正记录
          </h2>
          <span className="date-chip num">{ledger.length} 条</span>
        </div>
        <div className="panel-sub-note">
          分红、送转或调仓时通过等比调整除数，确保指数点位连续不跳空。
        </div>

        <div className="table-scroll">
          <table className="stock-table">
            <thead>
              <tr>
                <th>生效日期</th>
                <th>轨线</th>
                <th>事件类型</th>
                <th>标的</th>
                <th>修正前后点位</th>
              </tr>
            </thead>
            <tbody>
              {ledger.map((rec, idx) => (
                <tr key={`${rec.effective_date}-${rec.index_track}-${rec.affected_code}-${idx}`}>
                  <td className="num">{rec.effective_date}</td>
                  <td>
                    <span className="board-tag">{ledgerTrackLabel(rec.index_track)}</span>
                  </td>
                  <td>{EVENT_TYPE_LABELS[rec.event_type] ?? rec.event_type}</td>
                  <td>
                    {rec.affected_name}{' '}
                    {rec.affected_code !== 'ALL' && (
                      <span className="num" style={{ color: 'var(--text-muted)' }}>
                        {rec.affected_code}
                      </span>
                    )}
                  </td>
                  <td className="num">
                    {fmtNum(rec.index_point_before, 2)} → {fmtNum(rec.index_point_after, 2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Smart iPhone Standalone PWA Status / Install Guide */}
      <section className="panel" id="ios-install-guide">
        <div className="panel-header">
          <h2 className="panel-title">
            <Smartphone size={15} color="var(--gold)" />
            {standalone ? '独立 App 运行中' : '添加到 iPhone 主屏幕'}
          </h2>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
            <span className="date-chip">更新于 {fmtUtcToBeijing(summary.updated_at)}</span>
            {standalone && (
              <button
                type="button"
                className="pill-btn"
                onClick={() => setShowInstallGuide((v) => !v)}
                aria-expanded={showInstallGuide}
              >
                说明 <ChevronDown size={12} className={`chevron-rot ${showInstallGuide ? 'is-open' : ''}`} />
              </button>
            )}
          </div>
        </div>
        <Collapsible open={showInstallGuide}>
          <ol className="guide-steps">
            <li>
              <span className="step-num">1</span>
              <span>用 iPhone Safari 打开本页，点分享按钮（iOS 26 在三点菜单 ⋯ 内）→ 选择「添加到主屏幕」。</span>
            </li>
            <li>
              <span className="step-num">2</span>
              <span>保持开启「作为网页 App 打开」，点添加即可生成独立全屏图标。</span>
            </li>
            <li>
              <span className="step-num">3</span>
              <span>每个交易日 15:18 云端自动更新当日收盘、分红除权与 5 分钟分时，打开即看。</span>
            </li>
          </ol>
        </Collapsible>
      </section>
    </div>
  );
}
