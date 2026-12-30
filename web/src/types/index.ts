export type TrackKey = 'price' | 'tr' | 'ew';
export type PeriodKey = 'daily' | 'weekly' | 'monthly' | 'intraday';
export type ThemeMode = 'dark' | 'light';
export type MainOverlayMode = 'MA' | 'BBI' | 'ENE' | 'NONE';
export type EnePresetKey = 'index' | 'default';
export type SubIndicatorKey = 'MACD' | 'RSI' | 'VOL' | 'ENE_DEV';
export type AppTabKey = 'market' | 'constituents' | 'risk';
export type SafetyLevel = 'safe' | 'warning' | 'danger';
export type AnomalySeverity = 'critical' | 'warning' | 'info';
export type OwnershipType = 'central_soe' | 'local_soe' | 'private' | 'public';

export interface BondYields {
  cn10y: number;
  cn30y: number;
  date: string;
  source: string;
}

export interface SafetyOverview {
  safe: number;
  warning: number;
  danger: number;
  with_anomaly?: number;
  critical_anomaly?: number;
  below_net_asset?: number;
}

export interface OwnershipOverview {
  central_soe: number;
  local_soe: number;
  private: number;
  public: number;
}

export interface TrackStats {
  close: number;
  open: number;
  high: number;
  low: number;
  prev_close: number;
  change: number;
  change_pct: number;
  ret_5d: number | null;
  ret_20d: number | null;
  ret_60d: number | null;
  ret_250d: number | null;
  ret_ytd: number;
  ret_since_base: number;
}

export interface FibLevel {
  ratio: number;
  label: string;
  name: string;
  price: number;
  distance_pct: number;
  color: string;
  dashed: boolean;
  tip: string;
}

export interface FibSwing {
  valid: boolean;
  direction: 'UP' | 'DOWN';
  direction_label: string;
  start_index: number;
  start_date: string;
  start_price: number;
  end_index: number;
  end_date: string;
  end_price: number;
  p_low: number;
  p_high: number;
  amplitude_pct: number;
  is_narrow_range: boolean;
  levels: FibLevel[];
}

export interface ResonanceRuleStatus {
  rule_id: string;
  title: string;
  formula: string;
  triggered: boolean;
  strength: string;
  severity: 'bullish' | 'warning' | 'danger' | 'neutral';
  detail: string;
}

export interface ResonanceSignal {
  trade_date: string;
  rule_id: string;
  rule_name: string;
  strength: string;
  status: string;
  severity: 'bullish' | 'warning' | 'danger';
  index_point: number;
  fib_level: number | null;
  indicator_snapshot: Record<string, number | null>;
  message: string;
}

export interface FibAnalysis {
  swing: FibSwing;
  latest: {
    trade_date?: string;
    muted: boolean;
    mute_reason: string | null;
    signals: ResonanceSignal[];
    rules_status: ResonanceRuleStatus[];
  };
  history_events: ResonanceSignal[];
}

export interface SectorAttribution {
  sector: string;
  name: string;
  color: string;
  target_weight: number;
  current_weight: number;
  drift_pct: number;
  point_contribution: number;
  weighted_change_pct: number;
  up_count: number;
  flat_count: number;
  down_count: number;
  count: number;
}

export interface RiskRedline {
  id: string;
  name: string;
  limit: string;
  actual: string;
  detail: string;
  passed: boolean;
}

export interface RiskAudit {
  total_weight: number;
  hhi: number;
  effective_stocks: number;
  weighted_dividend_yield: number;
  weighted_purity: number;
  harmonic_pe: number;
  top5_weight: number;
  top10_weight: number;
  max_sector_drift: number;
  needs_special_rebalance: boolean;
  theoretical_daily_limit_pct: number;
  sector_weights: Record<string, number>;
  csi_l2_weights: Record<string, number>;
  redlines: RiskRedline[];
  all_redlines_passed: boolean;
}

export interface DivisorLedgerEntry {
  effective_date: string;
  index_track: string;
  event_type: string;
  affected_code: string;
  affected_name: string;
  divisor_before: number;
  divisor_after: number;
  index_point_before: number;
  index_point_after: number;
  details: Record<string, unknown>;
}

export interface LatestIndicators {
  ma5: number | null;
  ma10: number | null;
  ma20: number | null;
  ma120: number | null;
  ma200: number | null;
  bbi: number | null;
  dif: number;
  dea: number;
  macd: number;
  rsi6: number | null;
  rsi12: number | null;
  rsi24: number | null;
  rsi14: number | null;
  ene_index: { upper: number | null; mid: number | null; lower: number | null; dev_pct: number | null };
  ene_default: { upper: number | null; mid: number | null; lower: number | null; dev_pct: number | null };
}

export interface SummaryPayload {
  index_code: string;
  index_name: string;
  base_date: string;
  base_point: number;
  latest_trade_date: string;
  intraday_date: string;
  updated_at: string;
  total_trading_days: number;
  turnover_yi: number;
  up_count: number;
  flat_count: number;
  down_count: number;
  tracks: Record<TrackKey, TrackStats>;
  latest_indicators: LatestIndicators;
  fibonacci: {
    price: FibAnalysis;
    tr: FibAnalysis;
  };
  sectors: SectorAttribution[];
  risk_audit: RiskAudit;
  bond_yields?: BondYields;
  safety_overview?: SafetyOverview;
  ownership_overview?: OwnershipOverview;
  divisor_ledger: DivisorLedgerEntry[];
}

export interface OHLCBar {
  trade_date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  turnover_yi: number;
}

export interface Intraday5mPoint {
  trade_date: string;
  bar_time: string;
  price_point: number;
  tr_point: number;
  ew_point: number;
  cum_turnover_yi: number;
}

export interface KlinesPayload {
  latest_trade_date: string;
  intraday_date: string;
  daily: Record<TrackKey, OHLCBar[]>;
  weekly: Record<TrackKey, OHLCBar[]>;
  monthly: Record<TrackKey, OHLCBar[]>;
  intraday_5m: Intraday5mPoint[];
}

export interface ConstituentItem {
  seq: number;
  code: string;
  name: string;
  sector: string;
  sector_name: string;
  sub_segment: string;
  board: string;
  limit_pct: number;
  csi_l2: string;
  is_s5_hub: boolean;
  ownership_type?: OwnershipType;
  ownership_label?: string;
  actual_controller?: string;
  price: number;
  prev_close: number;
  change_pct: number;
  initial_weight: number;
  current_weight: number;
  ew_weight: number;
  weight_factor: number;
  point_contribution: number;
  purity: number;
  pe_ttm: number;
  pb_ratio?: number | null;
  is_below_net_asset?: boolean;
  dividend_yield: number;
  payout_ratio?: number | null;
  spread_30y?: number | null;
  safety_score?: number;
  safety_level?: SafetyLevel;
  safety_pass?: number;
  safety_red?: number;
  anomaly_count?: number;
  critical_anomaly_count?: number;
  turnover_yi: number;
  float_mcap_yi: number;
  is_suspended: boolean;
}

export interface ConstituentsPayload {
  latest_trade_date: string;
  total: number;
  bond_yields?: BondYields;
  safety_overview?: SafetyOverview;
  ownership_overview?: OwnershipOverview;
  sectors: SectorAttribution[];
  items: ConstituentItem[];
}

export interface StockAnomaly {
  id: string;
  category: string;
  severity: AnomalySeverity;
  severity_label: string;
  title: string;
  metric: string;
  evidence: string;
  action_tip: string;
}

export interface SafetyFactor {
  id: string;
  title: string;
  short_rule: string;
  weight: number;
  passed: boolean;
  status: 'pass' | 'fail' | 'info';
  badge: string;
  reason: string;
}

export interface FraudFlag {
  id: string;
  title: string;
  label: string;
  triggered: boolean;
  status: 'safe' | 'red' | 'info';
  badge: string;
  reason: string;
}

export interface BusinessLogic {
  demand: string;
  supply: string;
  model: string;
}

export interface StockAuditDetail {
  code: string;
  report_label: string;
  source: string;
  ownership_type?: OwnershipType;
  ownership_label?: string;
  actual_controller?: string;
  controlling_shareholder?: string | null;
  controller_ratio?: number | null;
  ownership_summary?: string;
  score: number;
  raw_score: number;
  level: SafetyLevel;
  verdict_pill: string;
  verdict_title: string;
  verdict_advice: string;
  pass_count: number;
  red_count: number;
  roic: number | null;
  roic_source: string | null;
  wacc: number;
  roic_spread: number | null;
  wacc_basis: string;
  pb_ratio?: number | null;
  bvps?: number | null;
  is_below_net_asset?: boolean;
  dividend_yield: number;
  ttm_dps: number;
  payout_ratio: number | null;
  payout_year: string | null;
  cn30y_yield: number;
  spread_30y: number;
  spread_label: string;
  anomalies?: StockAnomaly[];
  anomaly_count?: number;
  critical_anomaly_count?: number;
  warning_anomaly_count?: number;
  info_anomaly_count?: number;
  anomaly_scan_dimensions?: string[];
  factors: SafetyFactor[];
  frauds: FraudFlag[];
  business: BusinessLogic;
  f10_url: string;
}

export interface AuditsPayload {
  latest_trade_date: string;
  updated_at: string;
  bond_yields: BondYields;
  safety_overview: SafetyOverview;
  ownership_overview?: OwnershipOverview;
  items: Record<string, StockAuditDetail>;
}
