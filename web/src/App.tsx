import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickChart, Layers, ShieldCheck } from 'lucide-react';
import { ChartPanel } from './components/ChartPanel';
import { ConstituentsPanel } from './components/ConstituentsPanel';
import { useSlidingIndicator } from './components/Motion';
import { QuoteHeader } from './components/QuoteHeader';
import { ResonanceRadar } from './components/ResonanceRadar';
import { RiskLedgerPanel } from './components/RiskLedgerPanel';
import { StockAuditDrawer } from './components/StockAuditDrawer';
import type {
  AppTabKey,
  AuditsPayload,
  ConstituentItem,
  ConstituentsPayload,
  KlinesPayload,
  PeriodKey,
  SummaryPayload,
  ThemeMode,
  TrackKey,
} from './types';
import { idbGet, idbSet, requestPersistentStorage } from './utils/cache';
import { loadPrefs, resolveInitialTheme, saveManualTheme, savePrefs, TRACK_META } from './utils/prefs';

interface CachedBundle {
  summary: SummaryPayload;
  klines: KlinesPayload;
  constituents: ConstituentsPayload;
  audits: AuditsPayload | null;
}

interface ToastState {
  id: number;
  text: string;
  visible: boolean;
  tone: 'default' | 'error';
}

const CACHE_KEY = 'csn100a_bundle_v4';
const AUTO_REFRESH_INTERVAL_MS = 15 * 60 * 1000;
const TAB_INDEX: Record<AppTabKey, number> = {
  market: 0,
  constituents: 1,
  risk: 2,
};

async function fetchJson<T>(relativePath: string): Promise<T> {
  const bust = `t=${Date.now()}`;
  const sep = relativePath.includes('?') ? '&' : '?';
  const resp = await fetch(`${relativePath}${sep}${bust}`, { cache: 'no-store' });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} loading ${relativePath}`);
  }
  return resp.json() as Promise<T>;
}

export function App() {
  const initialPrefs = useMemo(() => loadPrefs(), []);
  const initialTheme = useMemo(() => resolveInitialTheme(), []);

  const [bundle, setBundle] = useState<CachedBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [refreshDone, setRefreshDone] = useState<boolean>(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const [track, setTrack] = useState<TrackKey>(initialPrefs.track);
  const [period, setPeriod] = useState<PeriodKey>(initialPrefs.period);
  const [tab, setTab] = useState<AppTabKey>('market');
  const [tabDir, setTabDir] = useState<-1 | 0 | 1>(0);
  const [selectedSector, setSelectedSector] = useState<string>('ALL');
  const [inspectedCode, setInspectedCode] = useState<string | null>(null);
  const [scrolledPastHero, setScrolledPastHero] = useState<boolean>(false);

  const [theme, setTheme] = useState<ThemeMode>(initialTheme.theme);
  const manualThemeRef = useRef<boolean>(initialTheme.isManual);
  const bundleRef = useRef<CachedBundle | null>(null);
  const lastFetchAtRef = useRef<number>(0);
  const toastHideTimerRef = useRef<number | null>(null);
  const toastUnmountTimerRef = useRef<number | null>(null);
  const toastSeqRef = useRef<number>(0);
  const refreshDoneTimerRef = useRef<number | null>(null);
  const themeTimerRef = useRef<number | null>(null);
  const navInnerRef = useRef<HTMLDivElement | null>(null);

  bundleRef.current = bundle;

  const navIndicator = useSlidingIndicator(navInnerRef, '.nav-item.active', [tab, Boolean(bundle)]);

  const showToast = useCallback((msg: string, tone: 'default' | 'error' = 'default') => {
    if (toastHideTimerRef.current) window.clearTimeout(toastHideTimerRef.current);
    if (toastUnmountTimerRef.current) window.clearTimeout(toastUnmountTimerRef.current);

    toastSeqRef.current += 1;
    const id = toastSeqRef.current;
    setToast({ id, text: msg, visible: true, tone });

    toastHideTimerRef.current = window.setTimeout(() => {
      setToast((cur) => (cur && cur.id === id ? { ...cur, visible: false } : cur));
      toastUnmountTimerRef.current = window.setTimeout(() => {
        setToast((cur) => (cur && cur.id === id ? null : cur));
      }, 200);
    }, 2200);
  }, []);

  useEffect(() => {
    return () => {
      if (toastHideTimerRef.current) window.clearTimeout(toastHideTimerRef.current);
      if (toastUnmountTimerRef.current) window.clearTimeout(toastUnmountTimerRef.current);
      if (refreshDoneTimerRef.current) window.clearTimeout(refreshDoneTimerRef.current);
      if (themeTimerRef.current) window.clearTimeout(themeTimerRef.current);
    };
  }, []);

  useEffect(() => {
    savePrefs({ track, period });
  }, [track, period]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    const metaTheme = document.getElementById('meta-theme-color');
    if (metaTheme) {
      metaTheme.setAttribute('content', theme === 'dark' ? '#0F172A' : '#FFFFFF');
    }
  }, [theme]);

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-color-scheme: light)');
    const onChange = (e: MediaQueryListEvent) => {
      if (!manualThemeRef.current) {
        setTheme(e.matches ? 'light' : 'dark');
      }
    };
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, []);

  // Scroll hysteresis: prevents compact header jitter when hovering near threshold
  useEffect(() => {
    const onScroll = () => {
      const y = window.scrollY;
      setScrolledPastHero((prev) => {
        if (!prev && y > 128) return true;
        if (prev && y < 72) return false;
        return prev;
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const loadNetworkData = useCallback(
    async (userTriggered = false) => {
      setRefreshing(true);
      setRefreshDone(false);
      if (refreshDoneTimerRef.current) window.clearTimeout(refreshDoneTimerRef.current);
      if (userTriggered && 'serviceWorker' in navigator && import.meta.env.PROD) {
        navigator.serviceWorker
          .getRegistration()
          .then((reg) => reg?.update())
          .catch(() => {});
      }
      try {
        const [summary, klines, constituents, audits] = await Promise.all([
          fetchJson<SummaryPayload>('./data/summary.json'),
          fetchJson<KlinesPayload>('./data/klines.json'),
          fetchJson<ConstituentsPayload>('./data/constituents.json'),
          fetchJson<AuditsPayload>('./data/audits.json').catch(() => null),
        ]);
        lastFetchAtRef.current = Date.now();
        const prevUpdated = bundleRef.current?.summary.updated_at;
        const hadAudits = Boolean(bundleRef.current?.audits);
        const changed = prevUpdated !== summary.updated_at || (!hadAudits && Boolean(audits));

        if (changed || !bundleRef.current) {
          const next: CachedBundle = { summary, klines, constituents, audits };
          setBundle(next);
          await idbSet(CACHE_KEY, next);
        }
        setError(null);

        if (userTriggered) {
          setRefreshDone(true);
          refreshDoneTimerRef.current = window.setTimeout(() => setRefreshDone(false), 1000);
          showToast(
            changed
              ? `已更新至 ${summary.latest_trade_date} 收盘`
              : `已是最新数据（${summary.latest_trade_date} 收盘）`
          );
        }
      } catch (err) {
        if (!bundleRef.current) {
          setError(err instanceof Error ? err.message : '数据加载失败');
        } else if (userTriggered) {
          showToast('当前网络不可用，展示本地缓存数据', 'error');
        }
      } finally {
        setRefreshing(false);
      }
    },
    [showToast]
  );

  useEffect(() => {
    let active = true;
    (async () => {
      requestPersistentStorage();
      const cached = await idbGet<CachedBundle>(CACHE_KEY);
      if (active && cached) {
        setBundle(cached);
      }
      if (active) {
        await loadNetworkData(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadNetworkData]);

  useEffect(() => {
    const onVisible = () => {
      if (
        document.visibilityState === 'visible' &&
        Date.now() - lastFetchAtRef.current > AUTO_REFRESH_INTERVAL_MS
      ) {
        loadNetworkData(false);
      }
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [loadNetworkData]);

  if (!bundle) {
    return (
      <div className="app-shell">
        <div className="skeleton-shell" aria-busy={!error} aria-live="polite">
          {error ? (
            <div className="loading-error-card">
              <strong>六张网100指数 (CSN100A)</strong>
              <p>数据加载失败：{error}</p>
              <button
                type="button"
                className="pill-btn active"
                onClick={() => loadNetworkData(true)}
              >
                重试加载
              </button>
            </div>
          ) : (
            <>
              <div className="skeleton-header">
                <div className="skeleton-row">
                  <div className="skel skel-title" />
                  <div className="skel skel-chip" />
                </div>
                <div className="skel skel-pill" />
                <div className="skeleton-hero">
                  <div className="skel skel-big-num" />
                  <div className="skeleton-grid-3">
                    <div className="skel skel-cell" />
                    <div className="skel skel-cell" />
                    <div className="skel skel-cell" />
                  </div>
                </div>
              </div>
              <div className="skeleton-card skel-chart" />
              <div className="skeleton-card skel-radar" />
            </>
          )}
        </div>
      </div>
    );
  }

  const { summary, klines, constituents, audits } = bundle;
  const effectivePeriod: PeriodKey =
    period === 'intraday' && klines.intraday_5m.length < 2 ? 'daily' : period;

  const activeBars =
    effectivePeriod === 'weekly'
      ? klines.weekly[track]
      : effectivePeriod === 'monthly'
        ? klines.monthly[track]
        : klines.daily[track];

  const activeFib = track === 'tr' ? summary.fibonacci.tr : summary.fibonacci.price;
  const isHeaderCompact = tab !== 'market' || scrolledPastHero;

  const inspectedStock: ConstituentItem | null = inspectedCode
    ? constituents.items.find((x) => x.code === inspectedCode) ?? null
    : null;
  const inspectedAudit = inspectedCode && audits ? audits.items[inspectedCode] ?? null : null;

  const switchTab = (nextTab: AppTabKey) => {
    if (nextTab === tab) {
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    setTabDir(TAB_INDEX[nextTab] > TAB_INDEX[tab] ? 1 : -1);
    setTab(nextTab);
    window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
  };

  const handleTrackChange = (nextTrack: TrackKey) => {
    if (nextTrack === track) return;
    setTrack(nextTrack);
    showToast(`已切换至${TRACK_META[nextTrack].label} · ${TRACK_META[nextTrack].hint}`);
  };

  const handleToggleTheme = () => {
    manualThemeRef.current = true;
    const root = document.documentElement;
    root.classList.add('theme-transitioning');
    if (themeTimerRef.current) window.clearTimeout(themeTimerRef.current);
    themeTimerRef.current = window.setTimeout(() => {
      root.classList.remove('theme-transitioning');
    }, 260);
    setTheme((prev) => {
      const next = prev === 'dark' ? 'light' : 'dark';
      saveManualTheme(next);
      return next;
    });
  };

  return (
    <div className="app-shell app-ready">
      <QuoteHeader
        summary={summary}
        track={track}
        onTrackChange={handleTrackChange}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        onRefresh={() => loadNetworkData(true)}
        refreshing={refreshing}
        refreshDone={refreshDone}
        compact={isHeaderCompact}
        onExpandHeader={() => {
          if (tab !== 'market') {
            setTabDir(-1);
            setTab('market');
          }
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }}
      />

      <main className="main-content">
        <div
          key={tab}
          className={`tab-pane ${tabDir > 0 ? 'from-right' : tabDir < 0 ? 'from-left' : ''}`}
        >
          {tab === 'market' && (
            <>
              <ChartPanel
                indexName={summary.index_name}
                activeStats={summary.tracks[track]}
                bars={activeBars}
                intraday5m={klines.intraday_5m}
                prevClose={summary.tracks[track].prev_close}
                track={track}
                period={effectivePeriod}
                onPeriodChange={setPeriod}
                theme={theme}
                fibSwing={activeFib.swing}
                onNotify={showToast}
              />
              <ResonanceRadar fib={activeFib} />
              <ConstituentsPanel
                sectors={summary.sectors}
                items={constituents.items}
                selectedSector={selectedSector}
                onSelectSector={setSelectedSector}
                onInspectStock={(item) => setInspectedCode(item.code)}
                bondYields={summary.bond_yields ?? constituents.bond_yields}
                safetyOverview={summary.safety_overview ?? constituents.safety_overview}
                ownershipOverview={summary.ownership_overview ?? constituents.ownership_overview}
                compact
                onOpenFull={(sec) => {
                  if (sec) setSelectedSector(sec);
                  setTabDir(1);
                  setTab('constituents');
                  window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
                }}
              />
            </>
          )}

          {tab === 'constituents' && (
            <ConstituentsPanel
              sectors={summary.sectors}
              items={constituents.items}
              selectedSector={selectedSector}
              onSelectSector={setSelectedSector}
              onInspectStock={(item) => setInspectedCode(item.code)}
              bondYields={summary.bond_yields ?? constituents.bond_yields}
              safetyOverview={summary.safety_overview ?? constituents.safety_overview}
              ownershipOverview={summary.ownership_overview ?? constituents.ownership_overview}
            />
          )}

          {tab === 'risk' && (
            <RiskLedgerPanel
              summary={summary}
              activeTrack={track}
              onSelectTrack={handleTrackChange}
            />
          )}
        </div>
      </main>

      <StockAuditDrawer
        stock={inspectedStock}
        audit={inspectedAudit}
        onClose={() => setInspectedCode(null)}
      />

      {toast && (
        <div
          key={toast.id}
          className={`toast-pill ${toast.visible ? 'is-visible' : 'is-leaving'} ${toast.tone === 'error' ? 'is-error' : ''}`}
          role="status"
          aria-live="polite"
          id="app-toast"
        >
          {toast.text}
        </div>
      )}

      <nav className="bottom-nav" aria-label="主导航">
        <div className="bottom-nav-inner" ref={navInnerRef}>
          <span
            className={`nav-active-pill ${navIndicator.animated ? 'is-animated' : ''}`}
            style={navIndicator.style}
            aria-hidden="true"
          />
          <button
            type="button"
            id="nav-market"
            className={`nav-item ${tab === 'market' ? 'active' : ''}`}
            onClick={() => switchTab('market')}
          >
            <CandlestickChart size={19} />
            <span>行情看盘</span>
          </button>
          <button
            type="button"
            id="nav-constituents"
            className={`nav-item ${tab === 'constituents' ? 'active' : ''}`}
            onClick={() => switchTab('constituents')}
          >
            <Layers size={19} />
            <span>赛道与成分</span>
          </button>
          <button
            type="button"
            id="nav-risk"
            className={`nav-item ${tab === 'risk' ? 'active' : ''}`}
            onClick={() => switchTab('risk')}
          >
            <ShieldCheck size={19} />
            <span>风控与台账</span>
          </button>
        </div>
      </nav>
    </div>
  );
}

export default App;
