import { useCallback, useEffect, useState } from 'react';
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

interface CachedBundle {
  summary: SummaryPayload;
  klines: KlinesPayload;
  constituents: ConstituentsPayload;
}

const CACHE_KEY = 'csn100a_bundle_v1';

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
  const [bundle, setBundle] = useState<CachedBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState<boolean>(false);

  const [track, setTrack] = useState<TrackKey>('price');
  const [period, setPeriod] = useState<PeriodKey>('daily');
  const [tab, setTab] = useState<AppTabKey>('market');
  const [theme, setTheme] = useState<ThemeMode>(() => {
    const saved = localStorage.getItem('csn100a_theme');
    return saved === 'light' ? 'light' : 'dark';
  });

  // Sync theme attribute & iOS status bar theme-color
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme);
    localStorage.setItem('csn100a_theme', theme);
    const metaTheme = document.getElementById('meta-theme-color');
    if (metaTheme) {
      metaTheme.setAttribute('content', theme === 'dark' ? '#0F172A' : '#FFFFFF');
    }
  }, [theme]);

  const loadNetworkData = useCallback(async () => {
    setRefreshing(true);
    try {
      const [summary, klines, constituents] = await Promise.all([
        fetchJson<SummaryPayload>('./data/summary.json'),
        fetchJson<KlinesPayload>('./data/klines.json'),
        fetchJson<ConstituentsPayload>('./data/constituents.json'),
      ]);
      const next: CachedBundle = { summary, klines, constituents };
      setBundle(next);
      setError(null);
      await idbSet(CACHE_KEY, next);
    } catch (err) {
      if (!bundle) {
        setError(err instanceof Error ? err.message : '数据加载失败');
      }
    } finally {
      setRefreshing(false);
    }
  }, [bundle]);

  // Cold-start instant boot from IndexedDB, then silent network refresh (Section 4.3)
  useEffect(() => {
    let active = true;
    (async () => {
      requestPersistentStorage();
      const cached = await idbGet<CachedBundle>(CACHE_KEY);
      if (active && cached) {
        setBundle(cached);
      }
      if (active) {
        await loadNetworkData();
      }
    })();
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!bundle) {
    return (
      <div className="loading-screen">
        <strong style={{ fontSize: 16 }}>六张网100指数 (CSN100A)</strong>
        <span>{error ? `加载失败：${error}` : '正在载入最新收盘数据与 380 日K线...'}</span>
        {error && (
          <button type="button" className="pill-btn active" onClick={loadNetworkData}>
            重试加载
          </button>
        )}
      </div>
    );
  }

  const { summary, klines, constituents } = bundle;
  const activeBars =
    period === 'weekly'
      ? klines.weekly[track]
      : period === 'monthly'
        ? klines.monthly[track]
        : klines.daily[track];

  const activeFib = track === 'tr' ? summary.fibonacci.tr : summary.fibonacci.price;

  const switchTab = (nextTab: AppTabKey) => {
    setTab(nextTab);
    window.scrollTo({ top: 0, behavior: 'instant' as ScrollBehavior });
  };

  return (
    <div className="app-shell">
      <QuoteHeader
        summary={summary}
        track={track}
        onTrackChange={setTrack}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onRefresh={loadNetworkData}
        refreshing={refreshing}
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
              period={period}
              onPeriodChange={setPeriod}
              theme={theme}
              fibSwing={activeFib.swing}
            />
            <ResonanceRadar fib={activeFib} />
            <ConstituentsPanel
              sectors={summary.sectors}
              items={constituents.items}
              compact
              onOpenFull={() => switchTab('constituents')}
            />
          </>
        )}

        {tab === 'constituents' && (
          <ConstituentsPanel sectors={summary.sectors} items={constituents.items} />
        )}

        {tab === 'risk' && <RiskLedgerPanel summary={summary} />}
      </main>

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
