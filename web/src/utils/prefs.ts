import type { EnePresetKey, MainOverlayMode, PeriodKey, SubIndicatorKey, ThemeMode, TrackKey } from '../types';

export interface UserPrefs {
  track: TrackKey;
  period: PeriodKey;
  mainOverlay: MainOverlayMode;
  enePreset: EnePresetKey;
  subIndicator: SubIndicatorKey;
  showAutoFib: boolean;
}

const PREFS_KEY = 'csn100a_prefs_v1';
const THEME_KEY = 'csn100a_theme';

export const DEFAULT_PREFS: UserPrefs = {
  track: 'price',
  period: 'daily',
  mainOverlay: 'MA',
  enePreset: 'index',
  subIndicator: 'MACD',
  showAutoFib: true,
};

export const TRACK_META: Record<
  TrackKey,
  { code: string; shortLabel: string; label: string; hint: string }
> = {
  price: {
    code: 'CSN100A',
    shortLabel: '价格',
    label: '价格指数',
    hint: '不含现金分红，符合日常看盘直觉',
  },
  tr: {
    code: 'CSN100A-TR',
    shortLabel: '全收益',
    label: '全收益',
    hint: '含现金分红再投资，反映真实复利',
  },
  ew: {
    code: 'CSN100A-EW',
    shortLabel: '等权',
    label: '赛道等权',
    hint: '各赛道内个股等权对照，弱化大盘权重',
  },
};

export function ledgerTrackLabel(raw: string): string {
  const k = raw.toUpperCase();
  if (k === 'PRICE') return '价格';
  if (k === 'TR') return '全收益';
  if (k === 'EW') return '等权';
  return raw;
}

export function loadPrefs(): UserPrefs {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (!raw) return DEFAULT_PREFS;
    const parsed = JSON.parse(raw) as Partial<UserPrefs>;
    return {
      track: parsed.track === 'tr' || parsed.track === 'ew' ? parsed.track : 'price',
      period:
        parsed.period === 'weekly' || parsed.period === 'monthly' || parsed.period === 'intraday'
          ? parsed.period
          : 'daily',
      mainOverlay:
        parsed.mainOverlay === 'BBI' || parsed.mainOverlay === 'ENE' || parsed.mainOverlay === 'NONE'
          ? parsed.mainOverlay
          : 'MA',
      enePreset: parsed.enePreset === 'default' ? 'default' : 'index',
      subIndicator:
        parsed.subIndicator === 'RSI' ||
        parsed.subIndicator === 'VOL' ||
        parsed.subIndicator === 'ENE_DEV'
          ? parsed.subIndicator
          : 'MACD',
      showAutoFib: typeof parsed.showAutoFib === 'boolean' ? parsed.showAutoFib : true,
    };
  } catch {
    return DEFAULT_PREFS;
  }
}

export function savePrefs(partial: Partial<UserPrefs>): void {
  try {
    const next = { ...loadPrefs(), ...partial };
    localStorage.setItem(PREFS_KEY, JSON.stringify(next));
  } catch {
    // Ignore storage quota errors
  }
}

export function resolveInitialTheme(): { theme: ThemeMode; isManual: boolean } {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === 'light' || saved === 'dark') {
      return { theme: saved, isManual: true };
    }
  } catch {
    // Ignore
  }
  if (typeof window !== 'undefined' && window.matchMedia) {
    const prefersLight = window.matchMedia('(prefers-color-scheme: light)').matches;
    return { theme: prefersLight ? 'light' : 'dark', isManual: false };
  }
  return { theme: 'dark', isManual: false };
}

export function saveManualTheme(theme: ThemeMode): void {
  try {
    localStorage.setItem(THEME_KEY, theme);
  } catch {
    // Ignore
  }
}

export function isStandalonePwa(): boolean {
  if (typeof window === 'undefined') return false;
  const nav = window.navigator as Navigator & { standalone?: boolean };
  return (
    nav.standalone === true ||
    window.matchMedia?.('(display-mode: standalone)').matches === true
  );
}
