import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { dispose, init, type Chart, type KLineData, type PeriodType } from 'klinecharts';
import { Compass, Magnet, RotateCw, Trash2, X } from 'lucide-react';
import type {
  EnePresetKey,
  FibSwing,
  Intraday5mPoint,
  MainOverlayMode,
  OHLCBar,
  PeriodKey,
  SubIndicatorKey,
  ThemeMode,
  TrackKey,
  TrackStats,
} from '../types';
import { dirClass, fmtNum, fmtSigned } from '../utils/format';
import { registerCsnIndicators } from '../utils/klineIndicators';
import { loadPrefs, savePrefs } from '../utils/prefs';
import { useSlidingIndicator } from './Motion';

interface ChartPanelProps {
  indexName: string;
  activeStats: TrackStats;
  bars: OHLCBar[];
  intraday5m: Intraday5mPoint[];
  prevClose: number;
  track: TrackKey;
  period: PeriodKey;
  onPeriodChange: (p: PeriodKey) => void;
  theme: ThemeMode;
  fibSwing: FibSwing;
  onNotify?: (msg: string) => void;
}

const SUB_TABS: { key: SubIndicatorKey; label: string }[] = [
  { key: 'MACD', label: 'MACD' },
  { key: 'RSI', label: 'RSI' },
  { key: 'VOL', label: '成交额' },
  { key: 'ENE_DEV', label: 'ENE偏离%' },
];

function PeriodTabBar({
  tabs,
  active,
  onChange,
  idPrefix,
  ariaLabel,
}: {
  tabs: { key: PeriodKey; label: string }[];
  active: PeriodKey;
  onChange: (p: PeriodKey) => void;
  idPrefix: string;
  ariaLabel: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const indicator = useSlidingIndicator(containerRef, '.period-tab.active', [active, tabs.length]);

  return (
    <div ref={containerRef} className="period-tabs" role="tablist" aria-label={ariaLabel}>
      <span
        className={`period-indicator ${indicator.animated ? 'is-animated' : ''}`}
        style={indicator.style}
        aria-hidden="true"
      />
      {tabs.map((t) => (
        <button
          key={t.key}
          id={`${idPrefix}-${t.key}`}
          type="button"
          role="tab"
          aria-selected={active === t.key}
          className={`period-tab ${active === t.key ? 'active' : ''}`}
          onClick={() => onChange(t.key)}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

/** Crisp Eastmoney/Tonghuashun style 『』 four-corner bracket fullscreen icon */
function CornerBracketIcon({ exit = false }: { exit?: boolean }) {
  if (exit) {
    return (
      <svg width="16" height="16" viewBox="0 0 18 18" fill="none" aria-hidden="true">
        <path d="M6.5 2.5V6.5H2.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M11.5 2.5V6.5H15.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M6.5 15.5V11.5H2.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        <path d="M11.5 15.5V11.5H15.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  return (
    <svg width="16" height="16" viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <path d="M2.5 6.5V3.5C2.5 2.95 2.95 2.5 3.5 2.5H6.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M11.5 2.5H14.5C15.05 2.5 15.5 2.95 15.5 3.5V6.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M2.5 11.5V14.5C2.5 15.05 2.95 15.5 3.5 15.5H6.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M11.5 15.5H14.5C15.05 15.5 15.5 15.05 15.5 14.5V11.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function dateStrToTs(d: string): number {
  const [y, m, day] = d.split('-').map(Number);
  return Date.UTC(y, (m || 1) - 1, day || 1, 7, 0, 0);
}

function buildChartStyles(theme: ThemeMode) {
  const isDark = theme === 'dark';
  const gridColor = isDark ? 'rgba(148, 163, 184, 0.08)' : 'rgba(15, 23, 42, 0.06)';
  const axisLineColor = isDark ? 'rgba(148, 163, 184, 0.2)' : '#CBD5E1';
  const textColor = isDark ? '#94A3B8' : '#475569';
  const upColor = isDark ? '#EF4444' : '#DC2626';
  const downColor = isDark ? '#10B981' : '#059669';

  return {
    grid: {
      horizontal: { color: gridColor },
      vertical: { color: gridColor },
    },
    candle: {
      bar: {
        upColor,
        downColor,
        noChangeColor: '#94A3B8',
        upBorderColor: upColor,
        downBorderColor: downColor,
        noChangeBorderColor: '#94A3B8',
        upWickColor: upColor,
        downWickColor: downColor,
        noChangeWickColor: '#94A3B8',
      },
      priceMark: {
        high: { color: textColor },
        low: { color: textColor },
        last: {
          upColor,
          downColor,
          noChangeColor: '#94A3B8',
          text: { color: '#FFFFFF' },
        },
      },
      tooltip: {
        text: { color: textColor, size: 11 },
      },
    },
    indicator: {
      bars: [
        {
          upColor,
          downColor,
          noChangeColor: '#94A3B8',
        },
      ],
      lines: [
        { color: '#F59E0B', size: 1.1 }, // MA5
        { color: '#38BDF8', size: 1.1 }, // MA10
        { color: '#EC4899', size: 1.6 }, // MA20 月线生命线
        { color: '#10B981', size: 1.2 }, // MA120
        { color: '#EF4444', size: 2.0 }, // MA200 年线牛熊线
      ],
      tooltip: {
        text: { color: textColor, size: 11 },
      },
    },
    xAxis: {
      axisLine: { color: axisLineColor },
      tickLine: { color: axisLineColor },
      tickText: { color: textColor, size: 10 },
    },
    yAxis: {
      axisLine: { color: axisLineColor },
      tickLine: { color: axisLineColor },
      tickText: { color: textColor, size: 10 },
    },
    separator: {
      color: axisLineColor,
    },
    crosshair: {
      horizontal: {
        line: { color: isDark ? '#64748B' : '#94A3B8' },
        text: { backgroundColor: isDark ? '#334155' : '#1E293B', color: '#F8FAFC' },
      },
      vertical: {
        line: { color: isDark ? '#64748B' : '#94A3B8' },
        text: { backgroundColor: isDark ? '#334155' : '#1E293B', color: '#F8FAFC' },
      },
    },
    overlay: {
      line: { color: '#F59E0B', size: 1.2 },
      text: { color: '#0F172A', backgroundColor: '#F59E0B' },
    },
  };
}

/**
 * Remaps viewport pointer/touch coordinates into KLineChart's internal unrotated coordinate space
 * when the fullscreen panel is CSS-rotated 90deg clockwise on a portrait-locked iPhone.
 */
function useRotatedPointerBridge(
  containerRef: React.RefObject<HTMLDivElement | null>,
  active: boolean
) {
  useEffect(() => {
    const root = containerRef.current;
    if (!active || !root) return;

    const mapPoint = (el: HTMLElement, vx: number, vy: number) => {
      const box = el.getBoundingClientRect();
      return {
        clientX: box.left + (vy - box.top),
        clientY: box.top + (box.right - vx),
      };
    };

    const handleMouse = (e: MouseEvent) => {
      if ((e as MouseEvent & { __csnMapped?: boolean }).__csnMapped) return;
      const target = e.target as HTMLElement | null;
      if (!target || !root.contains(target)) return;
      e.stopImmediatePropagation();
      const mapped = mapPoint(target, e.clientX, e.clientY);
      const synthetic = new MouseEvent(e.type, {
        bubbles: e.bubbles,
        cancelable: e.cancelable,
        view: e.view,
        detail: e.detail,
        screenX: e.screenX,
        screenY: e.screenY,
        clientX: mapped.clientX,
        clientY: mapped.clientY,
        ctrlKey: e.ctrlKey,
        altKey: e.altKey,
        shiftKey: e.shiftKey,
        metaKey: e.metaKey,
        button: e.button,
        buttons: e.buttons,
      });
      (synthetic as MouseEvent & { __csnMapped?: boolean }).__csnMapped = true;
      target.dispatchEvent(synthetic);
    };

    const handleTouch = (e: TouchEvent) => {
      if ((e as TouchEvent & { __csnMapped?: boolean }).__csnMapped) return;
      const target = e.target as HTMLElement | null;
      if (!target || !root.contains(target)) return;
      if (typeof Touch === 'undefined') return;
      e.stopImmediatePropagation();
      if (e.cancelable && e.type === 'touchmove') {
        e.preventDefault();
      }

      const cloneTouchList = (list: TouchList): Touch[] => {
        const out: Touch[] = [];
        for (let i = 0; i < list.length; i += 1) {
          const t = list[i];
          const mapped = mapPoint(target, t.clientX, t.clientY);
          out.push(
            new Touch({
              identifier: t.identifier,
              target: t.target,
              clientX: mapped.clientX,
              clientY: mapped.clientY,
              pageX: mapped.clientX,
              pageY: mapped.clientY,
              screenX: t.screenX,
              screenY: t.screenY,
              radiusX: t.radiusX,
              radiusY: t.radiusY,
              rotationAngle: t.rotationAngle,
              force: t.force,
            })
          );
        }
        return out;
      };

      try {
        const synthetic = new TouchEvent(e.type, {
          bubbles: e.bubbles,
          cancelable: e.cancelable,
          touches: cloneTouchList(e.touches),
          targetTouches: cloneTouchList(e.targetTouches),
          changedTouches: cloneTouchList(e.changedTouches),
        });
        (synthetic as TouchEvent & { __csnMapped?: boolean }).__csnMapped = true;
        target.dispatchEvent(synthetic);
      } catch {
        // Fallback if browser restricts TouchEvent constructor
      }
    };

    const mouseEvents: Array<keyof HTMLElementEventMap> = [
      'mousedown',
      'mousemove',
      'mouseup',
      'click',
      'dblclick',
    ];
    const touchEvents: Array<keyof HTMLElementEventMap> = [
      'touchstart',
      'touchmove',
      'touchend',
      'touchcancel',
    ];

    mouseEvents.forEach((ev) => root.addEventListener(ev, handleMouse as EventListener, { capture: true }));
    touchEvents.forEach((ev) =>
      root.addEventListener(ev, handleTouch as EventListener, { capture: true, passive: false })
    );

    return () => {
      mouseEvents.forEach((ev) =>
        root.removeEventListener(ev, handleMouse as EventListener, { capture: true })
      );
      touchEvents.forEach((ev) =>
        root.removeEventListener(ev, handleTouch as EventListener, { capture: true })
      );
    };
  }, [containerRef, active]);
}

function IntradayReplayView({
  points,
  prevClose,
  track,
  isFullscreen,
  isRotated90,
  onToggleFullscreen,
}: {
  points: Intraday5mPoint[];
  prevClose: number;
  track: TrackKey;
  isFullscreen: boolean;
  isRotated90: boolean;
  onToggleFullscreen: () => void;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const values = useMemo(
    () =>
      points.map((p) => (track === 'price' ? p.price_point : track === 'tr' ? p.tr_point : p.ew_point)),
    [points, track]
  );

  if (points.length < 2) {
    return (
      <div className="intraday-wrap" style={{ alignItems: 'center', justifyContent: 'center', height: 340 }}>
        <span style={{ color: 'var(--text-muted)' }}>暂无最近交易日分时回放数据</span>
      </div>
    );
  }

  const w = 720;
  const h = 290;
  const padL = 52;
  const padR = 16;
  const padT = 18;
  const padB = 28;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const minVal = Math.min(...values, prevClose);
  const maxVal = Math.max(...values, prevClose);
  const halfRange =
    Math.max(Math.abs(maxVal - prevClose), Math.abs(prevClose - minVal), prevClose * 0.004) * 1.15;
  const yTop = prevClose + halfRange;
  const yBot = prevClose - halfRange;

  const toX = (idx: number) => padL + (idx / (points.length - 1)) * plotW;
  const toY = (v: number) => padT + ((yTop - v) / (yTop - yBot)) * plotH;

  const polyline = values.map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`).join(' ');
  const areaPath = `M ${toX(0).toFixed(1)},${(padT + plotH).toFixed(1)} L ${values
    .map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`)
    .join(' L ')} L ${toX(values.length - 1).toFixed(1)},${(padT + plotH).toFixed(1)} Z`;

  const lastVal = values[values.length - 1];
  const isUp = lastVal >= prevClose;
  const lineColor = isUp ? 'var(--up)' : 'var(--down)';
  const activeIdx = hoverIdx ?? values.length - 1;
  const activePt = points[activeIdx];
  const activeVal = values[activeIdx];
  const activeChgPct = prevClose > 0 ? ((activeVal - prevClose) / prevClose) * 100 : 0;

  const updatePointer = (svg: SVGSVGElement, clientX: number, clientY: number) => {
    const rect = svg.getBoundingClientRect();
    const frac = isRotated90
      ? (clientY - rect.top) / Math.max(rect.height, 1)
      : (clientX - rect.left) / Math.max(rect.width, 1);
    const relX = frac * w;
    const idx = Math.round(((relX - padL) / plotW) * (points.length - 1));
    setHoverIdx(Math.max(0, Math.min(points.length - 1, idx)));
  };

  return (
    <div className={`intraday-wrap ${isFullscreen ? 'is-fullscreen' : ''}`} id="intraday-replay-view">
      <div className="intraday-meta">
        <span>
          {activePt.trade_date} <strong>{activePt.bar_time}</strong>（当日5分钟同步分时）
        </span>
        <span className={`num ${dirClass(activeVal - prevClose)}`} style={{ fontWeight: 700 }}>
          {fmtNum(activeVal, 2)} ({fmtSigned(activeChgPct, 2, '%')}) · 累额 {fmtNum(activePt.cum_turnover_yi, 1)}亿
        </span>
      </div>

      <div className="intraday-svg-box">
        <svg
          viewBox={`0 0 ${w} ${h}`}
          className="intraday-svg"
          preserveAspectRatio={isFullscreen ? 'none' : 'xMidYMid meet'}
          onMouseLeave={() => setHoverIdx(null)}
          onMouseMove={(e) => updatePointer(e.currentTarget, e.clientX, e.clientY)}
          onTouchMove={(e) => {
            if (e.touches[0]) {
              updatePointer(e.currentTarget, e.touches[0].clientX, e.touches[0].clientY);
            }
          }}
        >
          <defs>
            <linearGradient id="intradayFill" x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor={isUp ? '#EF4444' : '#10B981'} stopOpacity="0.24" />
              <stop offset="100%" stopColor={isUp ? '#EF4444' : '#10B981'} stopOpacity="0.01" />
            </linearGradient>
          </defs>

          {[yTop, prevClose, yBot].map((val, idx) => {
            const y = toY(val);
            const pct = ((val - prevClose) / prevClose) * 100;
            return (
              <g key={idx}>
                <line
                  x1={padL}
                  x2={w - padR}
                  y1={y}
                  y2={y}
                  stroke={idx === 1 ? 'var(--border-strong)' : 'var(--border-subtle)'}
                  strokeDasharray={idx === 1 ? '4 4' : '2 3'}
                />
                <text
                  x={padL - 6}
                  y={y + 4}
                  textAnchor="end"
                  fontSize="10"
                  fill={idx === 0 ? 'var(--up)' : idx === 2 ? 'var(--down)' : 'var(--text-muted)'}
                >
                  {fmtNum(val, 1)}
                </text>
                <text
                  x={w - padR - 2}
                  y={y - 4}
                  textAnchor="end"
                  fontSize="10"
                  fill={idx === 0 ? 'var(--up)' : idx === 2 ? 'var(--down)' : 'var(--text-muted)'}
                >
                  {idx === 1 ? '昨收 0.00%' : fmtSigned(pct, 2, '%')}
                </text>
              </g>
            );
          })}

          <path d={areaPath} fill="url(#intradayFill)" />
          <polyline fill="none" stroke={lineColor} strokeWidth="2.2" points={polyline} />

          <line
            x1={toX(activeIdx)}
            x2={toX(activeIdx)}
            y1={padT}
            y2={padT + plotH}
            stroke="var(--accent)"
            strokeDasharray="3 3"
            opacity="0.7"
          />
          <circle
            cx={toX(activeIdx)}
            cy={toY(activeVal)}
            r="8"
            fill={lineColor}
            opacity="0.18"
          />
          <circle
            cx={toX(activeIdx)}
            cy={toY(activeVal)}
            r="4"
            fill={lineColor}
            stroke="var(--bg-surface)"
            strokeWidth="1.5"
          />

          {['09:30', '10:30', '11:30/13:00', '14:00', '15:00'].map((lbl, idx) => {
            const x = padL + (idx / 4) * plotW;
            return (
              <text key={lbl} x={x} y={h - 8} textAnchor="middle" fontSize="10" fill="var(--text-muted)">
                {lbl}
              </text>
            );
          })}
        </svg>

        <button
          type="button"
          id={isFullscreen ? 'btn-chart-exit-fullscreen' : 'btn-chart-fullscreen'}
          className="chart-fullscreen-btn is-intraday"
          onClick={onToggleFullscreen}
          aria-label={isFullscreen ? '退出横屏全屏' : '横屏全屏查看走势'}
          title={isFullscreen ? '退出横屏全屏' : '横屏全屏查看走势'}
        >
          <CornerBracketIcon exit={isFullscreen} />
        </button>
      </div>
    </div>
  );
}

export function ChartPanel({
  indexName,
  activeStats,
  bars,
  intraday5m,
  prevClose,
  track,
  period,
  onPeriodChange,
  theme,
  fibSwing,
  onNotify,
}: ChartPanelProps) {
  const panelRef = useRef<HTMLElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<Chart | null>(null);
  const subPaneIdRef = useRef<string | null>(null);
  const barsRef = useRef<KLineData[]>([]);
  const pendingDrawIdRef = useRef<string | null>(null);
  const confirmTimerRef = useRef<number | null>(null);

  const initialPrefs = useMemo(() => loadPrefs(), []);
  const [mainOverlay, setMainOverlay] = useState<MainOverlayMode>(initialPrefs.mainOverlay);
  const [enePreset, setEnePreset] = useState<EnePresetKey>(initialPrefs.enePreset);
  const [showAutoFib, setShowAutoFib] = useState<boolean>(initialPrefs.showAutoFib);
  const [subIndicator, setSubIndicator] = useState<SubIndicatorKey>(initialPrefs.subIndicator);

  const [manualFibMode, setManualFibMode] = useState<boolean>(false);
  const [manualFibCount, setManualFibCount] = useState<number>(0);
  const [confirmClear, setConfirmClear] = useState<boolean>(false);

  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [forceRotate, setForceRotate] = useState<boolean | null>(null);
  const [viewport, setViewport] = useState<{ w: number; h: number }>(() => ({
    w: typeof window !== 'undefined' ? window.innerWidth : 390,
    h: typeof window !== 'undefined' ? window.innerHeight : 844,
  }));

  const hasIntraday = intraday5m.length >= 2;
  const isKlineMode = period !== 'intraday';
  const periodTabs = useMemo(() => {
    const base: { key: PeriodKey; label: string }[] = [
      { key: 'daily', label: '日K' },
      { key: 'weekly', label: '周K' },
      { key: 'monthly', label: '月K' },
    ];
    if (hasIntraday) {
      base.push({ key: 'intraday', label: '分时回放' });
    }
    return base;
  }, [hasIntraday]);

  const isPortraitViewport = viewport.h > viewport.w;
  const isRotated90 = isFullscreen && (forceRotate !== null ? forceRotate : isPortraitViewport);

  // Persist user's indicator preferences automatically
  useEffect(() => {
    savePrefs({ mainOverlay, enePreset, subIndicator, showAutoFib });
  }, [mainOverlay, enePreset, subIndicator, showAutoFib]);

  // Cleanup two-tap clear timer on unmount
  useEffect(() => {
    return () => {
      if (confirmTimerRef.current) window.clearTimeout(confirmTimerRef.current);
    };
  }, []);

  // Remap pointer/touch coordinates cleanly when CSS-rotated 90deg on portrait iPhone
  useRotatedPointerBridge(containerRef, isRotated90 && isKlineMode);

  // Track viewport size & orientation changes
  useEffect(() => {
    const updateViewport = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
      if (window.innerWidth >= window.innerHeight) {
        setForceRotate(null);
      }
    };
    window.addEventListener('resize', updateViewport);
    window.addEventListener('orientationchange', updateViewport);
    return () => {
      window.removeEventListener('resize', updateViewport);
      window.removeEventListener('orientationchange', updateViewport);
    };
  }, []);

  const exitFullscreen = useCallback(() => {
    setIsFullscreen(false);
    setForceRotate(null);
    try {
      const ori = screen.orientation as ScreenOrientation & { unlock?: () => void };
      ori?.unlock?.();
    } catch {
      // Ignore on iOS Safari
    }
    try {
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      }
    } catch {
      // Ignore
    }
  }, []);

  const enterFullscreen = useCallback(() => {
    setIsFullscreen(true);
    setForceRotate(null);
    try {
      const el = panelRef.current as (HTMLElement & { webkitRequestFullscreen?: () => Promise<void> }) | null;
      const req = el?.requestFullscreen?.() ?? el?.webkitRequestFullscreen?.();
      if (req && typeof req.then === 'function') {
        req
          .then(() => {
            try {
              const ori = screen.orientation as ScreenOrientation & { lock?: (o: string) => Promise<void> };
              ori?.lock?.('landscape')?.catch(() => {});
            } catch {
              // Ignore
            }
          })
          .catch(() => {});
      }
    } catch {
      // iOS Safari uses CSS landscape fullscreen overlay seamlessly
    }
  }, []);

  const toggleFullscreen = useCallback(() => {
    if (isFullscreen) {
      exitFullscreen();
    } else {
      enterFullscreen();
    }
  }, [isFullscreen, enterFullscreen, exitFullscreen]);

  useEffect(() => {
    if (!isFullscreen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') exitFullscreen();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [isFullscreen, exitFullscreen]);

  const klineData: KLineData[] = useMemo(
    () =>
      bars.map((b) => ({
        timestamp: dateStrToTs(b.trade_date),
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
        volume: b.turnover_yi,
        turnover: b.turnover_yi,
      })),
    [bars]
  );
  barsRef.current = klineData;

  // Keep KLineChart alive across daily/weekly/monthly (zero flicker, keeps manual lines intact!)
  useEffect(() => {
    if (!isKlineMode) return;
    const el = containerRef.current;
    if (!el) return;

    registerCsnIndicators();
    const chart = init(el, {
      locale: 'zh-CN',
      timezone: 'Asia/Shanghai',
      styles: buildChartStyles(theme) as never,
    });
    if (!chart) return;
    chartRef.current = chart;

    chart.setDataLoader({
      getBars: ({ callback }) => {
        callback(barsRef.current, false);
      },
    });
    chart.setSymbol({
      ticker: `CSN100A-${track.toUpperCase()}`,
      pricePrecision: 2,
      volumePrecision: 1,
    });
    const periodType: PeriodType = period === 'weekly' ? 'week' : period === 'monthly' ? 'month' : 'day';
    chart.setPeriod({ span: 1, type: periodType });
    chart.setBarSpace(period === 'daily' ? 7 : 10);

    const handleResize = () => chart.resize();
    window.addEventListener('resize', handleResize);

    return () => {
      window.removeEventListener('resize', handleResize);
      dispose(el);
      chartRef.current = null;
      subPaneIdRef.current = null;
      pendingDrawIdRef.current = null;
      setManualFibMode(false);
      setManualFibCount(0);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isKlineMode]);

  // Resize KLineChart cleanly on fullscreen / rotation / viewport size changes without clobbering user zoom
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !isKlineMode) return;
    const resizeChart = () => {
      const el = containerRef.current;
      if (subPaneIdRef.current && el) {
        const subH = isFullscreen
          ? Math.max(82, Math.min(130, Math.round(el.clientHeight * 0.28)))
          : 130;
        chart.setPaneOptions({ id: subPaneIdRef.current, height: subH });
      }
      chart.resize();
    };
    const raf = requestAnimationFrame(() => {
      resizeChart();
      setTimeout(resizeChart, 120);
    });
    return () => cancelAnimationFrame(raf);
  }, [isFullscreen, isRotated90, viewport.w, viewport.h, isKlineMode]);

  // Update theme styles live
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.setStyles(buildChartStyles(theme) as never);
  }, [theme]);

  // Update bars seamlessly when track or period changes (no destroy/recreate flash!)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !isKlineMode) return;
    chart.setSymbol({
      ticker: `CSN100A-${track.toUpperCase()}`,
      pricePrecision: 2,
      volumePrecision: 1,
    });
    const periodType: PeriodType = period === 'weekly' ? 'week' : period === 'monthly' ? 'month' : 'day';
    chart.setPeriod({ span: 1, type: periodType });
  }, [klineData, track, period, isKlineMode]);

  // Sync Main Chart Overlay Indicators (MA / BBI / ENE; tapping active pill toggles to naked candles)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !isKlineMode) return;

    chart.removeIndicator({ paneId: 'candle_pane' });
    if (mainOverlay === 'MA') {
      chart.createIndicator(
        { name: 'MA', paneId: 'candle_pane', calcParams: [5, 10, 20, 120, 200] },
        true
      );
    } else if (mainOverlay === 'BBI') {
      chart.createIndicator(
        { name: 'BBI', paneId: 'candle_pane', calcParams: [3, 6, 12, 24] },
        true
      );
    } else if (mainOverlay === 'ENE') {
      const params = enePreset === 'index' ? [10, 5, 5] : [10, 11, 9];
      chart.createIndicator(
        {
          name: 'ENE',
          paneId: 'candle_pane',
          shortName: enePreset === 'index' ? 'ENE(指数)' : 'ENE(东财)',
          calcParams: params,
        },
        true
      );
    }
  }, [mainOverlay, enePreset, isKlineMode]);

  // Sync Sub-pane Indicator
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !isKlineMode) return;

    if (subPaneIdRef.current) {
      chart.removeIndicator({ paneId: subPaneIdRef.current });
    }
    const indConfig =
      subIndicator === 'MACD'
        ? { name: 'MACD', calcParams: [12, 26, 9] }
        : subIndicator === 'RSI'
          ? { name: 'RSI_CN', calcParams: [6, 12, 24, 14] }
          : subIndicator === 'VOL'
            ? { name: 'VOL', shortName: '成交额(亿)', calcParams: [5, 10] }
            : { name: 'ENE_DEV', calcParams: enePreset === 'index' ? [10, 5, 5] : [10, 11, 9] };

    const id = chart.createIndicator(
      {
        ...indConfig,
        paneId: subPaneIdRef.current ?? undefined,
      },
      false
    );
    if (id && !subPaneIdRef.current) {
      const created = chart.getIndicators({ id });
      if (created.length > 0) {
        subPaneIdRef.current = created[0].paneId;
        const el = containerRef.current;
        const subH =
          isFullscreen && el ? Math.max(82, Math.min(130, Math.round(el.clientHeight * 0.28))) : 130;
        chart.setPaneOptions({ id: subPaneIdRef.current, height: subH });
      }
    }
  }, [subIndicator, enePreset, isKlineMode, isFullscreen]);

  // Sync Auto ZigZag Fibonacci overlay (daily chart only)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !isKlineMode) return;

    chart.removeOverlay({ groupId: 'auto_fib' });
    if (showAutoFib && period === 'daily' && fibSwing.valid && klineData.length > 0) {
      const startTs = dateStrToTs(fibSwing.start_date);
      const endTs = dateStrToTs(fibSwing.end_date);
      chart.createOverlay({
        name: 'fibonacciLine',
        groupId: 'auto_fib',
        paneId: 'candle_pane',
        lock: true,
        points: [
          { timestamp: startTs, value: fibSwing.start_price },
          { timestamp: endTs, value: fibSwing.end_price },
        ],
        styles: {
          line: { color: '#F59E0B', size: 1, style: 'dashed' },
          text: {
            color: theme === 'dark' ? '#FEF3C7' : '#78350F',
            backgroundColor: theme === 'dark' ? 'rgba(245, 158, 11, 0.25)' : 'rgba(245, 158, 11, 0.2)',
            size: 10,
          },
        },
      });
    }
  }, [showAutoFib, period, fibSwing, klineData, theme, isKlineMode]);

  // Tap active overlay again to toggle OFF to clean naked candles ("按下去有回应，再按能收回")
  const toggleMainOverlay = (key: Exclude<MainOverlayMode, 'NONE'>) => {
    setMainOverlay((cur) => {
      if (cur === key) {
        onNotify?.('已隐藏主图指标，切换为裸K');
        return 'NONE';
      }
      return key;
    });
  };

  // Reversible manual Fibonacci draw: tap once to draw, tap again to cancel
  const toggleManualFib = () => {
    const chart = chartRef.current;
    if (!chart) return;

    if (manualFibMode) {
      if (pendingDrawIdRef.current) {
        chart.removeOverlay({ id: pendingDrawIdRef.current });
        pendingDrawIdRef.current = null;
      }
      setManualFibMode(false);
      onNotify?.('已取消手动画线');
      return;
    }

    setManualFibMode(true);
    setConfirmClear(false);
    onNotify?.('已开启磁铁吸附：在K线上轻点2处波段高低点');
    const createdId = chart.createOverlay({
      name: 'fibonacciLine',
      groupId: 'manual_fib',
      paneId: 'candle_pane',
      mode: 'strong_magnet',
      onDrawEnd: () => {
        pendingDrawIdRef.current = null;
        setManualFibMode(false);
        setManualFibCount((c) => c + 1);
        onNotify?.('手动斐波那契波段已锁定');
      },
    });
    if (typeof createdId === 'string') {
      pendingDrawIdRef.current = createdId;
    }
  };

  // Two-tap safe clear so accidental thumb touches never wipe user drawings
  const handleClearManualFib = () => {
    const chart = chartRef.current;
    if (!chart || manualFibCount <= 0) return;

    if (!confirmClear) {
      setConfirmClear(true);
      if (confirmTimerRef.current) window.clearTimeout(confirmTimerRef.current);
      confirmTimerRef.current = window.setTimeout(() => setConfirmClear(false), 3000);
      return;
    }

    if (confirmTimerRef.current) window.clearTimeout(confirmTimerRef.current);
    chart.removeOverlay({ groupId: 'manual_fib' });
    pendingDrawIdRef.current = null;
    setManualFibMode(false);
    setManualFibCount(0);
    setConfirmClear(false);
    onNotify?.('已清除全部手动画线');
  };

  const panelClass = [
    'panel',
    isFullscreen ? 'chart-panel-fullscreen' : '',
    isRotated90 ? 'is-rotated-90' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <section ref={panelRef} className={panelClass} id="chart-panel">
      {/* Compact Landscape Fullscreen Top Info Bar */}
      {isFullscreen && (
        <div className="fs-topbar" id="chart-fullscreen-topbar">
          <div className="fs-quote-inline">
            <strong className="fs-title">{indexName}</strong>
            <span className={`num fs-price ${dirClass(activeStats.change)}`}>
              {fmtNum(activeStats.close, 2)}
            </span>
            <span className={`num fs-chg ${dirClass(activeStats.change)}`}>
              {fmtSigned(activeStats.change, 2)} ({fmtSigned(activeStats.change_pct, 2, '%')})
            </span>
          </div>

          <PeriodTabBar
            tabs={periodTabs}
            active={period}
            onChange={onPeriodChange}
            idPrefix="fs-period-tab"
            ariaLabel="全屏K线周期"
          />

          <div className="fs-actions">
            {isPortraitViewport && (
              <button
                type="button"
                id="btn-toggle-rotate"
                className={`pill-btn ${isRotated90 ? 'active' : ''}`}
                onClick={() => setForceRotate((prev) => !(prev !== null ? prev : isPortraitViewport))}
                title="切换横屏/竖屏视角"
              >
                <RotateCw
                  size={12}
                  className={`rotate-icon ${isRotated90 ? 'is-rotated' : ''}`}
                />{' '}
                {isRotated90 ? '横屏' : '竖屏'}
              </button>
            )}
            <button
              type="button"
              id="btn-fs-close"
              className="pill-btn"
              onClick={exitFullscreen}
              aria-label="退出全屏"
            >
              <X size={13} /> 退出
            </button>
          </div>
        </div>
      )}

      {/* Standard Period Selector Row (non-fullscreen) */}
      {!isFullscreen && (
        <div className="chart-period-bar">
          <PeriodTabBar
            tabs={periodTabs}
            active={period}
            onChange={onPeriodChange}
            idPrefix="period-tab"
            ariaLabel="K线周期"
          />
          {isKlineMode && <span className="sub-hint">长按查价 · 双指缩放</span>}
        </div>
      )}

      {!isKlineMode ? (
        <IntradayReplayView
          points={intraday5m}
          prevClose={prevClose}
          track={track}
          isFullscreen={isFullscreen}
          isRotated90={isRotated90}
          onToggleFullscreen={toggleFullscreen}
        />
      ) : (
        <>
          {/* Main Chart Overlay Pills: Only show controls relevant right now; tap active pill again to hide */}
          <div className="overlay-bar" aria-label="主图叠加指标">
            {(
              [
                { key: 'MA', label: 'MA均线', title: 'MA5/10/20/120/200（再点隐藏为裸K）' },
                { key: 'BBI', label: 'BBI多空', title: '多空分界线 3/6/12/24日（再点隐藏）' },
                { key: 'ENE', label: 'ENE轨道', title: '轨道支撑压力线（再点隐藏）' },
              ] as const
            ).map((ov) => (
              <button
                key={ov.key}
                id={`overlay-btn-${ov.key}`}
                type="button"
                className={`pill-btn ${mainOverlay === ov.key ? 'active' : ''}`}
                onClick={() => toggleMainOverlay(ov.key)}
                title={ov.title}
              >
                {ov.label}
              </button>
            ))}

            {mainOverlay === 'ENE' && (
              <>
                <span className="pill-divider chip-enter" />
                <button
                  type="button"
                  id="ene-preset-toggle"
                  className="pill-btn active-gold chip-enter"
                  onClick={() => {
                    const next = enePreset === 'index' ? 'default' : 'index';
                    setEnePreset(next);
                    onNotify?.(
                      next === 'index'
                        ? '已切换 ENE(10,5,5) 指数低波动适配参数'
                        : '已切换 ENE(10,11,9) 东财个股默认参数'
                    );
                  }}
                  title="点击在指数适配(10,5,5)与东财默认(10,11,9)间切换"
                >
                  {enePreset === 'index' ? '(10,5,5)指数适配' : '(10,11,9)东财默认'}
                </button>
              </>
            )}

            <span className="pill-divider" />
            {period === 'daily' && fibSwing.valid && (
              <button
                type="button"
                id="btn-toggle-autofib"
                className={`pill-btn chip-enter ${showAutoFib ? 'active-gold' : ''}`}
                onClick={() => setShowAutoFib((v) => !v)}
                title="自动识别主波段并绘制斐波那契五级回撤线"
              >
                <Compass size={12} /> 自动斐波那契
              </button>
            )}
            <button
              type="button"
              id="btn-manual-fib"
              className={`pill-btn ${manualFibMode ? 'active' : ''}`}
              onClick={toggleManualFib}
              title={manualFibMode ? '再点一次取消当前画线' : '开启强磁铁吸附，轻点2处波段极值画线'}
            >
              <Magnet size={12} /> {manualFibMode ? '点2处高低点 (再点取消)' : '手动画线'}
            </button>
            {manualFibCount > 0 && (
              <button
                type="button"
                id="btn-clear-manual-fib"
                className={`pill-btn chip-enter ${confirmClear ? 'is-danger-confirm confirm-arm' : ''}`}
                onClick={handleClearManualFib}
                title="需连续点击两次以防误触清除"
              >
                <Trash2 size={12} /> {confirmClear ? '再点确认清除?' : `清画线(${manualFibCount})`}
              </button>
            )}
          </div>

          {/* KLineChart v10 Canvas Wrapper + Bottom-Right 『』 Fullscreen Button */}
          <div className="chart-stage-wrap">
            <div ref={containerRef} className="chart-stage" id="klinechart-canvas" />
            <button
              type="button"
              id={isFullscreen ? 'btn-chart-exit-fullscreen' : 'btn-chart-fullscreen'}
              className="chart-fullscreen-btn"
              onClick={toggleFullscreen}
              aria-label={isFullscreen ? '退出横屏全屏' : '横屏全屏看图'}
              title={isFullscreen ? '退出横屏全屏' : '横屏全屏看图'}
            >
              <CornerBracketIcon exit={isFullscreen} />
            </button>
          </div>

          {/* Synced Sub-pane Indicator Switcher */}
          <div className="sub-bar" aria-label="副图指标切换">
            <div className="sub-pills">
              {SUB_TABS.map((s) => (
                <button
                  key={s.key}
                  id={`sub-btn-${s.key}`}
                  type="button"
                  className={`pill-btn ${subIndicator === s.key ? 'active' : ''}`}
                  onClick={() => setSubIndicator(s.key)}
                >
                  {s.label}
                </button>
              ))}
            </div>
            <span key={subIndicator} className="sub-hint code-swap">
              {subIndicator === 'MACD'
                ? 'A股2倍红绿柱 (12,26,9)'
                : subIndicator === 'RSI'
                  ? 'RSI14 ≤ 30 视为超卖'
                  : subIndicator === 'ENE_DEV'
                    ? '收盘价相对轨道中线偏离%'
                    : '100只成分股汇总成交额(亿)'}
            </span>
          </div>
        </>
      )}
    </section>
  );
}
