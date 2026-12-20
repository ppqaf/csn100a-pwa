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
}

const PERIOD_TABS: { key: PeriodKey; label: string }[] = [
  { key: 'daily', label: '日K' },
  { key: 'weekly', label: '周K' },
  { key: 'monthly', label: '月K' },
  { key: 'intraday', label: '分时回放' },
];

const SUB_TABS: { key: SubIndicatorKey; label: string }[] = [
  { key: 'MACD', label: 'MACD(2x)' },
  { key: 'RSI', label: 'RSI(6/12/24/14)' },
  { key: 'VOL', label: '成交额(亿)' },
  { key: 'ENE_DEV', label: 'ENE偏离%' },
];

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
        { color: '#EF4444', size: 2.0 }, // MA200 年线牛熊线 (加粗)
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
      // For 90deg clockwise rotation:
      // localX = vy - box.top, localY = box.right - vx
      // KLineChart computes x = clientX - box.left, y = clientY - box.top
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
        <span style={{ color: 'var(--text-muted)' }}>暂无最近交易日5分钟同步分时回放数据</span>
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
          {activePt.trade_date} <strong>{activePt.bar_time}</strong>（100只成分股5分钟同步截面合成）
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
}: ChartPanelProps) {
  const panelRef = useRef<HTMLElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<Chart | null>(null);
  const subPaneIdRef = useRef<string | null>(null);
  const barsRef = useRef<KLineData[]>([]);

  const [mainOverlay, setMainOverlay] = useState<MainOverlayMode>('MA');
  const [enePreset, setEnePreset] = useState<EnePresetKey>('index');
  const [showAutoFib, setShowAutoFib] = useState<boolean>(true);
  const [manualFibMode, setManualFibMode] = useState<boolean>(false);
  const [subIndicator, setSubIndicator] = useState<SubIndicatorKey>('MACD');

  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [forceRotate, setForceRotate] = useState<boolean | null>(null);
  const [viewport, setViewport] = useState<{ w: number; h: number }>(() => ({
    w: typeof window !== 'undefined' ? window.innerWidth : 390,
    h: typeof window !== 'undefined' ? window.innerHeight : 844,
  }));

  const isPortraitViewport = viewport.h > viewport.w;
  // Auto-rotate 90deg into landscape when fullscreen is opened on a portrait phone;
  // automatically un-rotates if user physically rotates phone sideways.
  const isRotated90 = isFullscreen && (forceRotate !== null ? forceRotate : isPortraitViewport);

  // Remap pointer/touch coordinates cleanly when CSS-rotated 90deg on portrait iPhone
  useRotatedPointerBridge(containerRef, isRotated90 && period !== 'intraday');

  // Track viewport size & orientation changes
  useEffect(() => {
    const updateViewport = () => {
      setViewport({ w: window.innerWidth, h: window.innerHeight });
      if (window.innerWidth >= window.innerHeight) {
        // Device is physically landscape; reset manual rotate override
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
    // Best-effort native fullscreen + landscape lock on Android/Desktop (gracefully ignored on iOS Safari)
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
      // iOS Safari uses our CSS landscape fullscreen overlay seamlessly
    }
  }, []);

  const toggleFullscreen = useCallback(() => {
    if (isFullscreen) {
      exitFullscreen();
    } else {
      enterFullscreen();
    }
  }, [isFullscreen, enterFullscreen, exitFullscreen]);

  // Lock background page scroll + handle ESC key + sync native fullscreen exit
  useEffect(() => {
    if (!isFullscreen) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') exitFullscreen();
    };
    const onFsChange = () => {
      // Only exit if browser natively entered and then user pressed Esc to leave native fullscreen
      // (Avoids exiting on iOS where document.fullscreenElement is always null)
    };
    window.addEventListener('keydown', onKeyDown);
    document.addEventListener('fullscreenchange', onFsChange);
    return () => {
      document.body.style.overflow = prevOverflow;
      window.removeEventListener('keydown', onKeyDown);
      document.removeEventListener('fullscreenchange', onFsChange);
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

  // Initialize KLineChart v10 instance when not in intraday SVG mode
  useEffect(() => {
    if (period === 'intraday') return;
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
    };
  }, [period]);

  // Resize KLineChart cleanly whenever fullscreen / rotation / viewport dimensions change
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || period === 'intraday') return;
    const resizeChart = () => {
      const el = containerRef.current;
      if (subPaneIdRef.current && el) {
        const subH = isFullscreen
          ? Math.max(82, Math.min(130, Math.round(el.clientHeight * 0.28)))
          : 130;
        chart.setPaneOptions({ id: subPaneIdRef.current, height: subH });
      }
      chart.resize();
      if (isFullscreen) {
        chart.setBarSpace(period === 'daily' ? 6 : 9);
      } else {
        chart.setBarSpace(period === 'daily' ? 7 : 10);
      }
    };
    const raf = requestAnimationFrame(() => {
      resizeChart();
      setTimeout(resizeChart, 120);
    });
    return () => cancelAnimationFrame(raf);
  }, [isFullscreen, isRotated90, viewport.w, viewport.h, period]);

  // Update theme styles live
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.setStyles(buildChartStyles(theme) as never);
  }, [theme]);

  // Reload bars when track or bars change
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || period === 'intraday') return;
    chart.setSymbol({
      ticker: `CSN100A-${track.toUpperCase()}`,
      pricePrecision: 2,
      volumePrecision: 1,
    });
    const periodType: PeriodType = period === 'weekly' ? 'week' : period === 'monthly' ? 'month' : 'day';
    chart.setPeriod({ span: 1, type: periodType });
  }, [klineData, track, period]);

  // Sync Main Chart Overlay Indicators (MA5/10/20/120/200 | BBI | ENE dual-preset)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || period === 'intraday') return;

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
  }, [mainOverlay, enePreset, period, track]);

  // Sync Sub-pane Indicator (MACD 2x | RSI Wilder | Turnover VOL | ENE_DEV)
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || period === 'intraday') return;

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
  }, [subIndicator, enePreset, period, track, isFullscreen]);

  // Sync Auto ZigZag Fibonacci overlay on daily chart
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || period === 'intraday') return;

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
  }, [showAutoFib, period, fibSwing, klineData, theme]);

  const startManualFib = () => {
    const chart = chartRef.current;
    if (!chart) return;
    setManualFibMode(true);
    chart.createOverlay({
      name: 'fibonacciLine',
      groupId: 'manual_fib',
      paneId: 'candle_pane',
      mode: 'strong_magnet',
      onDrawEnd: () => setManualFibMode(false),
    });
  };

  const clearManualFib = () => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.removeOverlay({ groupId: 'manual_fib' });
    setManualFibMode(false);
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

          <div className="period-tabs" role="tablist" aria-label="全屏K线周期">
            {PERIOD_TABS.map((t) => (
              <button
                key={t.key}
                id={`fs-period-tab-${t.key}`}
                type="button"
                role="tab"
                aria-selected={period === t.key}
                className={`period-tab ${period === t.key ? 'active' : ''}`}
                onClick={() => onPeriodChange(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="fs-actions">
            {isPortraitViewport && (
              <button
                type="button"
                id="btn-toggle-rotate"
                className={`pill-btn ${isRotated90 ? 'active' : ''}`}
                onClick={() => setForceRotate((prev) => !(prev !== null ? prev : isPortraitViewport))}
                title="切换横屏/竖屏视角"
              >
                <RotateCw size={12} /> {isRotated90 ? '横屏' : '竖屏'}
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
          <div className="period-tabs" role="tablist" aria-label="K线周期">
            {PERIOD_TABS.map((t) => (
              <button
                key={t.key}
                id={`period-tab-${t.key}`}
                type="button"
                role="tab"
                aria-selected={period === t.key}
                className={`period-tab ${period === t.key ? 'active' : ''}`}
                onClick={() => onPeriodChange(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>
          {period !== 'intraday' && <span className="sub-hint">长按十字查价 · 双指缩放</span>}
        </div>
      )}

      {period === 'intraday' ? (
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
          {/* Main Chart Overlay Pills (Anti-crowding Design, Section 5.2) */}
          <div className="overlay-bar" aria-label="主图叠加指标">
            {(
              [
                { key: 'MA', label: 'MA(5/10/20/120/200)' },
                { key: 'BBI', label: 'BBI多空' },
                { key: 'ENE', label: 'ENE轨道' },
                { key: 'NONE', label: '裸K' },
              ] as const
            ).map((ov) => (
              <button
                key={ov.key}
                id={`overlay-btn-${ov.key}`}
                type="button"
                className={`pill-btn ${mainOverlay === ov.key ? 'active' : ''}`}
                onClick={() => setMainOverlay(ov.key)}
              >
                {ov.label}
              </button>
            ))}

            {mainOverlay === 'ENE' && (
              <>
                <span className="pill-divider" />
                <button
                  type="button"
                  id="ene-preset-toggle"
                  className="pill-btn active-gold"
                  onClick={() => setEnePreset((p) => (p === 'index' ? 'default' : 'index'))}
                  title="点击在指数适配(10,5,5)与东财默认(10,11,9)间切换"
                >
                  {enePreset === 'index' ? '参数: (10,5,5)指数适配' : '参数: (10,11,9)东财默认'}
                </button>
              </>
            )}

            <span className="pill-divider" />
            <button
              type="button"
              id="btn-toggle-autofib"
              className={`pill-btn ${showAutoFib ? 'active-gold' : ''}`}
              onClick={() => setShowAutoFib((v) => !v)}
              title="ATR自适应ZigZag自动斐波那契回撤"
            >
              <Compass size={12} /> 自动斐波那契
            </button>
            <button
              type="button"
              id="btn-manual-fib"
              className={`pill-btn ${manualFibMode ? 'active' : ''}`}
              onClick={startManualFib}
              title="开启强磁铁吸附，轻点两处波段极值K线手动锁点画线"
            >
              <Magnet size={12} /> {manualFibMode ? '请轻点2处极值K线...' : '手动磁铁画线'}
            </button>
            <button
              type="button"
              id="btn-clear-manual-fib"
              className="pill-btn"
              onClick={clearManualFib}
              title="清除手动斐波那契画线"
            >
              <Trash2 size={12} /> 清画线
            </button>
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
            <span className="sub-hint">
              {subIndicator === 'MACD'
                ? 'A股2倍柱标准 (12,26,9)'
                : subIndicator === 'RSI'
                  ? 'Wilder递推平滑 · RSI14≤30超卖'
                  : subIndicator === 'ENE_DEV'
                    ? '收盘价相对ENE中轨偏离率%'
                    : '100只成分股汇总成交额'}
            </span>
          </div>
        </>
      )}
    </section>
  );
}
