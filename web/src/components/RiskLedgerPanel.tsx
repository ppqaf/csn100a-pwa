import { BookOpen, CheckCircle2, ShieldCheck, Smartphone, XCircle } from 'lucide-react';
import type { SummaryPayload } from '../types';
import { dirClass, fmtNum, fmtSigned, fmtUtcToBeijing } from '../utils/format';

interface RiskLedgerPanelProps {
  summary: SummaryPayload;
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

export function RiskLedgerPanel({ summary }: RiskLedgerPanelProps) {
  const { risk_audit: audit, divisor_ledger: ledger, tracks } = summary;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {/* Portfolio Institutional Health KPIs */}
      <section className="panel" id="risk-health-panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <ShieldCheck size={16} color="var(--ok)" />
            七道风控红线实时体检
          </h2>
          <span className={`status-badge ${audit.all_redlines_passed ? 'ok' : 'danger'}`}>
            {audit.all_redlines_passed ? '7/7 全部合规' : '触发红线提醒'}
          </span>
        </div>

        <div className="kpi-grid">
          <div className="kpi-box">
            <div className="kpi-label">等效持股数 N_eff</div>
            <div className="kpi-value num">{fmtNum(audit.effective_stocks, 2)}只</div>
            <div className="kpi-sub num">HHI 指数 {fmtNum(audit.hhi, 2)}</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">加权股息率 (TTM)</div>
            <div className="kpi-value num is-up">{fmtNum(audit.weighted_dividend_yield, 2)}%</div>
            <div className="kpi-sub num">调和 PE {fmtNum(audit.harmonic_pe, 2)}x</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">加权业务纯度</div>
            <div className="kpi-value num">{fmtNum(audit.weighted_purity, 2)}%</div>
            <div className="kpi-sub num">理论单日极限 ±{fmtNum(audit.theoretical_daily_limit_pct, 2)}%</div>
          </div>
          <div className="kpi-box">
            <div className="kpi-label">赛道最大漂移</div>
            <div className="kpi-value num">{fmtNum(audit.max_sector_drift, 2)}%</div>
            <div className="kpi-sub">
              {audit.needs_special_rebalance ? '超过±1%触发特别再平衡' : '阈值 ±1.00% 内稳健运行'}
            </div>
          </div>
        </div>

        <div className="redline-list">
          {audit.redlines.map((r) => (
            <div key={r.id} className="redline-row">
              <div className="redline-info">
                <span className="redline-title">
                  {r.id} · {r.name}
                </span>
                <span className="redline-sub">
                  红线 {r.limit} · {r.detail}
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

      {/* Scheme 1 vs Scheme 3 Performance Comparison */}
      <section className="panel" id="scheme-compare-panel">
        <div className="panel-header">
          <h2 className="panel-title">双方案风格对照（方案一 vs 方案三）</h2>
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
                  { key: 'price', label: '方案一 · 价格指数', sub: '纯度+赛道封顶 (日常看盘)' },
                  { key: 'tr', label: '方案一 · 全收益 TR', sub: '含红利再投资 (真实复利)' },
                  { key: 'ew', label: '方案三 · 赛道等权', sub: '赛道定额等权 (零维护对照)' },
                ] as const
              ).map((row) => {
                const t = tracks[row.key];
                return (
                  <tr key={row.key}>
                    <td>
                      <div className="stock-name-cell">
                        <span className="stock-name">{row.label}</span>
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
            中证除数修正台账 (divisor_ledger)
          </h2>
          <span className="date-chip num">{ledger.length} 条记录</span>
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
                    <span className="board-tag">{rec.index_track}</span>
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

      {/* iPhone Standalone PWA Install Guide (Section 4.1 & 4.3) */}
      <section className="panel" id="ios-install-guide">
        <div className="panel-header">
          <h2 className="panel-title">
            <Smartphone size={15} color="var(--gold)" />
            iPhone 主屏幕安装与每日更新说明
          </h2>
          <span className="date-chip">更新时间 {fmtUtcToBeijing(summary.updated_at)}</span>
        </div>
        <ol className="guide-steps">
          <li>
            <span className="step-num">1</span>
            <span>在 iPhone Safari 中打开本页面 HTTPS 地址，点击地址栏旁分享按钮（iOS 26 紧凑布局位于三点菜单 ⋯ 内）。</span>
          </li>
          <li>
            <span className="step-num">2</span>
            <span>选择「添加到主屏幕」，确认开启「作为网页 App 打开（Open as Web App）」，点击添加即可生成独立全屏图标。</span>
          </li>
          <li>
            <span className="step-num">3</span>
            <span>首次点击桌面图标请在联网状态下完成初始化；后续每次打开都会秒读本地 IndexedDB 缓存并静默同步最新收盘数据。</span>
          </li>
          <li>
            <span className="step-num">4</span>
            <span>每个交易日 15:15 后 GitHub Actions 自动拉取 100 只成分股收盘价、分红除权与 5 分钟同步走势，无需家里开电脑。</span>
          </li>
        </ol>
      </section>
    </div>
  );
}
