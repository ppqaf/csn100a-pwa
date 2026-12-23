import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickChart, Layers, ShieldCheck } from 'lucide-react';
import { ChartPanel } from './components/ChartPanel';
import { ConstituentsPanel } from './components/ConstituentsPanel';
import { QuoteHeader } from './components/QuoteHeader';
import { ResonanceRadar } from './components/ResonanceRadar';
import { RiskLedgerPanel } from './components/RiskLedgerPanel';
import type {
  AppTabKey,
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
}

const CACHE_KEY = 'csn100a_bundle_v1';
const AUTO_REFRESH_INTERVAL_MS = 15 * 60 * 1000;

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
  const [toast, setToast] = useState<string | null>(null);

  const [track, setTrack] = useState<TrackKey>(initialPrefs.track);
  const [period, setPeriod] = useState<PeriodKey>(initialPrefs.period);
  const [tab, setTab] = useState<AppTabKey>('market');
  const [selectedSector, setSelectedSector] = useState<string>('ALL');
  const [scrolledPastHero, setScrolledPastHero] = useState<boolean>(false);

  const [theme, setTheme] = useState<ThemeMode>(initialTheme.theme);
  const manualThemeRef = useRef<boolean>(initialTheme.isManual);
  const bundleRef = useRef<CachedBundle | null>(null);
  const lastFetchAtRef = useRef<number>(0);
  const toastTimerRef = useRef<number | null>(null);

  bundleRef.current = bundle;

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2200);
  }, []);

  useEffect(() => {
    return () => {
      if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    };
  }, []);

  // Persist track & period automatically
  useEffect(() => {
    savePrefs({ track, period });
  }, [track, period]);

  // Sync theme attribute, status bar color, and follow OS theme unless user manually toggled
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

  // Auto-compact sticky header when scrolling down on Market tab to give maximum chart/list height
  useEffect(() => {
    const onScroll = () => {
      setScrolledPastHero(window.scrollY > 110);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const loadNetworkData = useCallback(
    async (userTriggered = false) => {
      setRefreshing(true);
      try {
        const [summary, klines, constituents] = await Promise.all([
          fetchJson<SummaryPayload>('./data/summary.json'),
          fetchJson<KlinesPayload>('./data/klines.json'),
          fetchJson<ConstituentsPayload>('./data/constituents.json'),
        ]);
        lastFetchAtRef.current = Date.now();
        const prevUpdated = bundleRef.current?.summary.updated_at;
        const changed = prevUpdated !== summary.updated_at;

        // Avoid unnecessary re-renders if server data hasn't changed (never disturb user's zoom/scroll)
        if (changed || !bundleRef.current) {
          const next: CachedBundle = { summary, klines, constituents };
          setBundle(next);
          await idbSet(CACHE_KEY, next);
        }
        setError(null);

        if (userTriggered) {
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
          showToast('当前网络不可用，展示本地缓存数据');
        }
      } finally {
        setRefreshing(false);
      }
    },
    [showToast]
  );

  // Cold-start instant boot from IndexedDB, then silent network refresh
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

  // Silently check for fresh daily close data when user reopens the iPhone app after 15+ min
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
      <div className="loading-screen">
        <strong style={{ fontSize: 16 }}>六张网100指数 (CSN100A)</strong>
        <span>{error ? `加载失败：${error}` : '正在载入最新收盘数据与历史K线...'}</span>
        {error && (
          <button type="button" className="pill-btn active" onClick={() => loadNetworkData(true)}>
            重试加载
          </button>
        )}
      </div>
    );
  }

  const { summary, klines, constituents } = bundle;
  // Auto-fallback to daily if saved period was intraday but no intraday data exists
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

  const switchTab = (nextTab: AppTabKey) => {
    if (nextTab === tab) {
      // Native iOS tab-bar habit: tapping active tab again smoothly scrolls back to top
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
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
    setTheme((prev) => {
      const next = prev === 'dark' ? 'light' : 'dark';
      saveManualTheme(next);
      return next;
    });
  };

  return (
    <div className="app-shell">
      <QuoteHeader
        summary={summary}
        track={track}
        onTrackChange={handleTrackChange}
        theme={theme}
        onToggleTheme={handleToggleTheme}
        onRefresh={() => loadNetworkData(true)}
        refreshing={refreshing}
        compact={isHeaderCompact}
        onExpandHeader={() => {
          if (tab !== 'market') {
            setTab('market');
          }
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }}
      />

      <main className="main-content">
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
              compact
              onOpenFull={(sec) => {
                if (sec) setSelectedSector(sec);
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
          />
        )}

        {tab === 'risk' && (
          <RiskLedgerPanel
            summary={summary}
            activeTrack={track}
            onSelectTrack={handleTrackChange}
          />
        )}
      </main>

      {toast && (
        <div className="toast-pill" role="status" aria-live="polite" id="app-toast">
          {toast}
        </div>
      )}

      <nav className="bottom-nav" aria-label="主导航">
        <div className="bottom-nav-inner">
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
