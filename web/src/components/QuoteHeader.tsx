import { useRef } from 'react';
import { Check, Moon, RefreshCw, Sun } from 'lucide-react';
import type { SummaryPayload, ThemeMode, TrackKey } from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';
import { TRACK_META } from '../utils/prefs';
import { AnimatedNumber, useSlidingIndicator } from './Motion';

interface QuoteHeaderProps {
  summary: SummaryPayload;
  track: TrackKey;
  onTrackChange: (track: TrackKey) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onRefresh: () => void;
  refreshing: boolean;
  refreshDone?: boolean;
  compact: boolean;
  onExpandHeader?: () => void;
}

const TRACK_KEYS: TrackKey[] = ['price', 'tr', 'ew'];

function TrackSegmentedControl({
  track,
  onTrackChange,
  mini = false,
}: {
  track: TrackKey;
  onTrackChange: (track: TrackKey) => void;
  mini?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const indicator = useSlidingIndicator(containerRef, '.track-btn.active', [track, mini]);

  return (
    <div
      ref={containerRef}
      className={`track-switch ${mini ? 'is-mini' : ''}`}
      role="tablist"
      aria-label="指数轨线切换"
    >
      <span
        className={`track-thumb ${indicator.animated ? 'is-animated' : ''}`}
        style={indicator.style}
        aria-hidden="true"
      />
      {TRACK_KEYS.map((key) => (
        <button
          key={key}
          id={`track-tab-${key}`}
          type="button"
          role="tab"
          aria-selected={track === key}
          className={`track-btn ${track === key ? 'active' : ''}`}
          onClick={() => onTrackChange(key)}
        >
          {mini ? TRACK_META[key].shortLabel : TRACK_META[key].label}
        </button>
      ))}
    </div>
  );
}

function RefreshActionIcon({ refreshing, done }: { refreshing: boolean; done: boolean }) {
  if (done && !refreshing) {
    return (
      <span key="done" className="icon-morph is-ok">
        <Check size={14} />
      </span>
    );
  }
  return (
    <span key="idle" className="icon-morph">
      <RefreshCw size={14} className={refreshing ? 'spin' : undefined} />
    </span>
  );
}

function ThemeActionIcon({ theme }: { theme: ThemeMode }) {
  return (
    <span key={theme} className="icon-morph">
      {theme === 'dark' ? <Sun size={14} /> : <Moon size={14} />}
    </span>
  );
}

export function QuoteHeader({
  summary,
  track,
  onTrackChange,
  theme,
  onToggleTheme,
  onRefresh,
  refreshing,
  refreshDone = false,
  compact,
  onExpandHeader,
}: QuoteHeaderProps) {
  const stats = summary.tracks[track];
  const colorCls = dirClass(stats.change);
  const meta = TRACK_META[track];

  if (compact) {
    const shortTitle = summary.index_name.replace(/指数$/, '');
    return (
      <header className="quote-header is-compact" id="quote-header">
        <div className="compact-row">
          <button
            type="button"
            className="compact-quote-btn"
            onClick={onExpandHeader}
            title="点击回到顶部查看完整行情"
          >
            <strong className="compact-name">{shortTitle}</strong>
            <AnimatedNumber
              value={stats.close}
              format={(n) => fmtNum(n, 2)}
              className={`num compact-pt ${colorCls}`}
            />
            <AnimatedNumber
              value={stats.change_pct}
              format={(n) => fmtSigned(n, 2, '%')}
              className={`num compact-pct ${colorCls}`}
            />
          </button>

          <div className="compact-right">
            <TrackSegmentedControl track={track} onTrackChange={onTrackChange} mini />
            <button
              type="button"
              id="btn-refresh-data"
              className={`icon-btn ${refreshDone ? 'is-done' : ''}`}
              onClick={onRefresh}
              aria-label="刷新最新数据"
              title="刷新最新收盘数据"
            >
              <RefreshActionIcon refreshing={refreshing} done={refreshDone} />
            </button>
            <button
              type="button"
              id="btn-toggle-theme"
              className="icon-btn"
              onClick={onToggleTheme}
              aria-label={theme === 'dark' ? '切换浅色模式' : '切换暗黑模式'}
              title={theme === 'dark' ? '切换浅色模式' : '切换暗黑模式'}
            >
              <ThemeActionIcon theme={theme} />
            </button>
          </div>
        </div>
      </header>
    );
  }

  return (
    <header className="quote-header is-expanded" id="quote-header">
      <div className="header-top-row">
        <div className="brand-title">
          <h1>{summary.index_name}</h1>
          <span key={meta.code} className="brand-code code-swap">
            {meta.code}
          </span>
        </div>
        <div className="header-actions">
          <span className="date-chip num" title={`基日 ${summary.base_date} = 1000.00`}>
            收盘 {summary.latest_trade_date}
          </span>
          <button
            type="button"
            id="btn-refresh-data"
            className={`icon-btn ${refreshDone ? 'is-done' : ''}`}
            onClick={onRefresh}
            aria-label="刷新最新数据"
            title="刷新最新收盘数据"
          >
            <RefreshActionIcon refreshing={refreshing} done={refreshDone} />
          </button>
          <button
            type="button"
            id="btn-toggle-theme"
            className="icon-btn"
            onClick={onToggleTheme}
            aria-label={theme === 'dark' ? '切换浅色模式' : '切换暗黑模式'}
            title={theme === 'dark' ? '切换浅色模式' : '切换暗黑模式'}
          >
            <ThemeActionIcon theme={theme} />
          </button>
        </div>
      </div>

      <div className="track-row">
        <TrackSegmentedControl track={track} onTrackChange={onTrackChange} />
        <span key={track} className="track-micro-hint code-swap">
          {meta.hint}
        </span>
      </div>

      <div className="quote-hero">
        <div className="quote-main">
          <div className={`quote-point num ${colorCls}`}>
            <AnimatedNumber value={stats.close} format={(n) => fmtNum(n, 2)} />
          </div>
          <div className={`quote-delta num ${colorCls}`}>
            <AnimatedNumber value={stats.change} format={(n) => fmtSigned(n, 2)} />
            <AnimatedNumber value={stats.change_pct} format={(n) => fmtSigned(n, 2, '%')} />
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
              <span className="is-up">涨{summary.up_count}</span>
              <span className="is-flat">平{summary.flat_count}</span>
              <span className="is-down">跌{summary.down_count}</span>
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
