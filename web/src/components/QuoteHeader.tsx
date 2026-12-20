import { Moon, RefreshCw, Sun } from 'lucide-react';
import type { SummaryPayload, ThemeMode, TrackKey } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';

interface QuoteHeaderProps {
  summary: SummaryPayload;
  track: TrackKey;
  onTrackChange: (track: TrackKey) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onRefresh: () => void;
  refreshing: boolean;
}

const TRACK_LABELS: { key: TrackKey; label: string }[] = [
  { key: 'price', label: '价格指数' },
  { key: 'tr', label: '全收益 TR' },
  { key: 'ew', label: '赛道等权 EW' },
];

export function QuoteHeader({
  summary,
  track,
  onTrackChange,
  theme,
  onToggleTheme,
  onRefresh,
  refreshing,
}: QuoteHeaderProps) {
  const stats = summary.tracks[track];
  const colorCls = dirClass(stats.change);

  return (
    <header className="quote-header" id="quote-header">
      <div className="header-top-row">
        <div className="brand-title">
          <h1>{summary.index_name}</h1>
          <span className="brand-code">
            {track === 'price' ? 'CSN100A' : track === 'tr' ? 'CSN100A-TR' : 'CSN100A-EW'}
          </span>
        </div>
        <div className="header-actions">
          <span className="date-chip num" title={`基日 ${summary.base_date} = 1000.00`}>
            收盘 {summary.latest_trade_date}
          </span>
          <button
            type="button"
            id="btn-refresh-data"
            className="icon-btn"
            onClick={onRefresh}
            aria-label="刷新最新数据"
            title="刷新最新收盘数据"
          >
            <RefreshCw size={14} className={refreshing ? 'spin' : undefined} />
          </button>
          <button
            type="button"
            id="btn-toggle-theme"
            className="icon-btn"
            onClick={onToggleTheme}
            aria-label={theme === 'dark' ? '切换浅色模式' : '切换暗黑模式'}
            title={theme === 'dark' ? '切换东财经典浅色' : '切换专业暗黑模式'}
          >
            {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
          </button>
        </div>
      </div>

      <div className="track-switch" role="tablist" aria-label="指数轨线切换">
        {TRACK_LABELS.map((item) => (
          <button
            key={item.key}
            id={`track-tab-${item.key}`}
            type="button"
            role="tab"
            aria-selected={track === item.key}
            className={`track-btn ${track === item.key ? 'active' : ''}`}
            onClick={() => onTrackChange(item.key)}
          >
            {item.label}
          </button>
        ))}
      </div>

      <div className="quote-hero">
        <div className="quote-main">
          <div className={`quote-point num ${colorCls}`}>{fmtNum(stats.close, 2)}</div>
          <div className={`quote-delta num ${colorCls}`}>
            <span>{fmtSigned(stats.change, 2)}</span>
            <span>{fmtSigned(stats.change_pct, 2, '%')}</span>
          </div>
        </div>

        <div className="quote-metrics">
          <div className="q-metric">
            <span className="q-label">今开</span>
            <span className={`q-val num ${dirClass(stats.open - stats.prev_close)}`}>
              {fmtNum(stats.open, 2)}
            </span>
          </div>
          <div className="q-metric">
            <span className="q-label">最高</span>
            <span className={`q-val num ${dirClass(stats.high - stats.prev_close)}`}>
              {fmtNum(stats.high, 2)}
            </span>
          </div>
          <div className="q-metric">
            <span className="q-label">最低</span>
            <span className={`q-val num ${dirClass(stats.low - stats.prev_close)}`}>
              {fmtNum(stats.low, 2)}
            </span>
          </div>
          <div className="q-metric">
            <span className="q-label">昨收</span>
            <span className="q-val num">{fmtNum(stats.prev_close, 2)}</span>
          </div>
          <div className="q-metric">
            <span className="q-label">成交额</span>
            <span className="q-val num">{fmtNum(summary.turnover_yi, 1)}亿</span>
          </div>
          <div className="q-metric">
            <span className="q-label">涨平跌</span>
            <span className="breadth-inline num">
              <span className="is-up">{summary.up_count}</span>
              <span className="is-flat">{summary.flat_count}</span>
              <span className="is-down">{summary.down_count}</span>
            </span>
          </div>
        </div>
      </div>

      <div className="return-strip" aria-label="区间收益率">
        <div className="ret-chip num">
          <span>近5日</span>
          <strong className={dirClass(stats.ret_5d)}>{fmtSigned(stats.ret_5d, 2, '%')}</strong>
        </div>
        <div className="ret-chip num">
          <span>近20日</span>
          <strong className={dirClass(stats.ret_20d)}>{fmtSigned(stats.ret_20d, 2, '%')}</strong>
        </div>
        <div className="ret-chip num">
          <span>近60日</span>
          <strong className={dirClass(stats.ret_60d)}>{fmtSigned(stats.ret_60d, 2, '%')}</strong>
        </div>
        <div className="ret-chip num">
          <span>今年来</span>
          <strong className={dirClass(stats.ret_ytd)}>{fmtSigned(stats.ret_ytd, 2, '%')}</strong>
        </div>
        <div className="ret-chip num">
          <span>近1年</span>
          <strong className={dirClass(stats.ret_250d)}>{fmtSigned(stats.ret_250d, 2, '%')}</strong>
        </div>
        <div className="ret-chip num">
          <span>基日来</span>
          <strong className={dirClass(stats.ret_since_base)}>{fmtSigned(stats.ret_since_base, 2, '%')}</strong>
        </div>
      </div>
    </header>
  );
}
