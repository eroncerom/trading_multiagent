export interface MacroBenchmarkMetrics {
  price: number;
  daily_change_pct: number;
  intraday_from_open_pct: number;
  effective_drop_pct: number;
  vwap: number;
  above_vwap: boolean;
}

export interface MacroRegimeState {
  enabled: boolean;
  status: "RISK_ON" | "CAUTION" | "RISK_OFF_LOCKDOWN";
  semaphore: "GREEN" | "YELLOW" | "RED";
  veto_active: boolean;
  score_boost_required: number;
  reason: string;
  spy: MacroBenchmarkMetrics;
  qqq: MacroBenchmarkMetrics;
  market_breadth: {
    total_assets: number;
    advancing_assets: number;
    declining_assets: number;
    advancing_pct: number;
    falling_knives_count: number;
  };
  vetoed_opportunities_count: number;
  vetoed_tickers: string[];
  cooldown_remaining_minutes: number;
  updated_at: string;
}

export interface ScannerStatus {
  running: boolean;
  is_scanning_now: boolean;
  execution_mode: "MANUAL" | "FULL_AUTO";
  interval_seconds: number;
  session_mode: "TIMED" | "UNLIMITED";
  session_duration_minutes: number | null;
  session_ends_at: string | null;
  session_remaining_seconds: number | null;
  started_at: string | null;
  elapsed_seconds: number;
  max_session_drawdown_pct: number;
  current_session_drawdown_pct: number;
  hard_stop_equity_4pct: number;
  portfolio_value: number;
  portfolio_source: string;
  scan_count: number;
  last_scan_duration_ms: number | null;
  last_stop_reason: string | null;
  last_error: string | null;
  tickers_count: number;
  clusters_count?: number;
  active_subagents?: string[];
  trigger_agent?: {
    agent_name: string;
    agent_role: string;
    status: string;
    signals_in_queue: number;
    total_dispatched: number;
    last_dispatched_at: string | null;
    last_dispatched_ticker: string | null;
  };
  macro_regime?: MacroRegimeState;
}

export interface LiveSummary {
  effective_portfolio_value: number;
  portfolio_source: string;
  alpaca_connected: boolean;
  alpaca_mode: string;
  alpaca_raw_equity: number | null;
  buying_power: number | null;
  cash: number | null;
  daily_pnl_usd: number | null;
  daily_pnl_pct: number | null;
  open_risk_exposure_usd: number;
  open_risk_exposure_pct: number;
  hard_stop_4pct_price: number;
  current_drawdown_pct: number;
  active_positions: PositionItem[];
  closed_trades: ClosedTradeItem[];
  macro_regime?: MacroRegimeState;
  performance?: {
    total_closed_trades: number;
    win_rate_pct: number | null;
    profit_factor: number | null;
    avg_rr_ratio: number | null;
    net_realized_pnl_usd: number;
    equity_curve: { timestamp: string | null; equity: number }[];
  };
}

export interface NetZeroShieldInfo {
  active: boolean;
  banked_realized_pnl_usd: number;
  banked_shares: number;
  banked_exit_price: number | null;
  zero_loss_sl_price: number;
  realistic_ceiling_tp_price: number | null;
  worst_case_net_total_usd: number;
  target_net_total_usd: number;
}

export interface PositionItem {
  symbol: string;
  qty: number;
  side: string;
  avg_entry_price: number;
  current_price: number;
  market_value: number;
  unrealized_pl: number;
  unrealized_plpc: number;
  stop_loss_price: number | null;
  take_profit_price: number | null;
  tp1_price?: number | null;
  tp1_qty?: number | null;
  tp2_price?: number | null;
  tp2_qty?: number | null;
  is_split_scale_out?: boolean;
  net_zero_shield?: NetZeroShieldInfo | null;
  sl_to_tp_progress_pct: number | null;
}

export interface ClosedTradeItem {
  trade_id: string;
  ticker: string;
  shares: number;
  entry_price: number;
  exit_price: number;
  exit_reason: string;
  opened_at: string;
  closed_at: string;
  duration_seconds: number | null;
  realized_pnl_usd: number;
  realized_pnl_pct: number;
  execution_mode: string;
}

export interface ExpertCriterion {
  label: string;
  passed: boolean;
  detail: string;
}

export interface ChartPatternInfo {
  pattern: string;
  label: string;
  status: "CONFIRMED" | "FORMING" | "NONE";
  confidence: number;
  neckline: number;
  projected_target: number;
  invalidation_price: number;
  pattern_height_pct: number;
  span_bars: number;
  breakout_rvol: number;
  detail: string;
}

export interface HourlyConfirmationInfo {
  available: boolean;
  confirmed: boolean;
  hourly_close?: number;
  hourly_ema20?: number;
  hourly_rsi?: number;
  reason: string;
}

export interface DowTrendInfo {
  trend_direction: "UPTREND" | "DOWNTREND" | "SIDEWAYS" | "UNKNOWN";
  trend_label: string;
  higher_highs: boolean;
  higher_lows: boolean;
  lower_highs: boolean;
  lower_lows: boolean;
  broke_last_swing_low: boolean;
  broke_last_swing_high: boolean;
  last_swing_high: number | null;
  last_swing_low: number | null;
  slope_20d_pct: number;
  slope_60d_pct: number;
  summary: string;
}

export interface SupportResistanceZone {
  price: number;
  touches: number;
  polarity_flip?: boolean;
  recency_bars_ago?: number;
}

export interface SupportResistanceInfo {
  nearest_support: SupportResistanceZone | null;
  nearest_resistance: SupportResistanceZone | null;
  at_support_zone: boolean;
  under_immediate_resistance: boolean;
  dist_to_support_pct: number | null;
  dist_to_resistance_pct: number | null;
}

export interface CandlestickAnalysisInfo {
  bias: "BULLISH" | "BEARISH" | "NEUTRAL";
  primary_pattern: string | null;
  primary_label: string | null;
  bullish_patterns?: { code: string; label: string }[];
  bearish_patterns?: { code: string; label: string }[];
}

export interface TechnicalAnalysisInfo {
  status: "DONE" | "UNAVAILABLE";
  verdict: "APPROVE" | "WATCHLIST" | "REJECT";
  confidence: number;
  headline: string;
  trend_ok: boolean;
  pattern_status: "CONFIRMED" | "FORMING" | "NONE";
  best_pattern?: ChartPatternInfo | null;
  bearish_pattern?: ChartPatternInfo | null;
  dow_trend?: DowTrendInfo | null;
  support_resistance?: SupportResistanceInfo | null;
  candlesticks_1d?: CandlestickAnalysisInfo | null;
  candlesticks_1h?: CandlestickAnalysisInfo | null;
  hourly_confirmation?: HourlyConfirmationInfo;
  checks?: ExpertCriterion[];
  reasons?: string[];
}

export interface DualGateInfo {
  passed: boolean;
  status:
    | "APPROVED"
    | "APPROVED_WITH_CAUTION"
    | "APPROVED_TECH_FALLBACK"
    | "BLOCKED_BOTH"
    | "BLOCKED_FUNDAMENTAL"
    | "BLOCKED_TECHNICAL"
    | "WATCHLIST_TECHNICAL";
  fail_closed: boolean;
  fundamental_ok: boolean;
  fundamental_verdict: string;
  hard_catalyst_risk?: boolean;
  technical_ok: boolean;
  technical_verdict: string;
  reason: string;
}

export interface MarketWatchItem {
  ticker: string;
  cluster_id?: string;
  price: number;
  ema_20?: number;
  ema20_slope_pct?: number;
  sma_50?: number;
  sma_200: number;
  adx: number;
  plus_di?: number;
  minus_di?: number;
  di_spread?: number;
  rsi_14?: number;
  stoch_k: number;
  stoch_d: number;
  atr_14: number;
  rvol_20?: number;
  ret_1d_pct?: number;
  ret_5d_pct?: number;
  close_location_value?: number;
  candle_body_atr?: number;
  falling_knife?: boolean;
  short_term_bias?: string;
  quant_score?: number;
  expert_summary?: string;
  expert_criteria?: ExpertCriterion[];
  market_regime: string;
  signal_triggered: boolean;
  technical_analysis?: TechnicalAnalysisInfo;
  provisional_stop_loss: number;
  provisional_take_profit: number;
  rejection_reason?: string;
  updated_at: string;
}

export interface AiAdvice {
  status: "DONE" | "PENDING" | "UNAVAILABLE";
  verdict?: "APPROVE" | "CAUTION" | "REJECT" | null;
  hard_catalyst_risk?: boolean;
  confidence?: number;
  headline?: string;
  rationale?: string[];
  key_risks?: string[];
  data_limits?: string;
  reason?: string;
  latency_ms?: number;
  sources?: { title: string; uri: string }[];
  requested_at?: string;
}

export interface EarningsGuardInfo {
  checked: boolean;
  next_earnings_date: string | null;
  hours_to_earnings: number | null;
  days_to_earnings: number | null;
  blackout_active: boolean;
  blackout_hours: number;
  reason: string | null;
}

export interface OpportunityItem {
  opportunity_id: string;
  ticker: string;
  cluster_id?: string;
  market_regime: string;
  short_term_bias?: string;
  quant_score?: number;
  falling_knife?: boolean;
  expert_summary?: string;
  expert_criteria?: ExpertCriterion[];
  entry_price: number;
  ema_20?: number;
  ema20_slope_pct?: number;
  sma_50?: number;
  sma_200: number;
  atr_14: number;
  rsi_14?: number;
  rvol_20?: number;
  ret_1d_pct?: number;
  ret_5d_pct?: number;
  close_location_value?: number;
  candle_body_atr?: number;
  stoch_k: number;
  stoch_d: number;
  adx: number;
  plus_di?: number;
  minus_di?: number;
  di_spread?: number;
  detected_at: string;
  status: string;
  order_sizing: {
    shares_to_buy: number;
    total_capital_allocated: number;
    portfolio_allocation_pct: number;
    max_capital_allowed_per_trade: number;
    allocation_tier: string;
    sizing_capped_by: string;
    entry_limit_price: number;
    stop_loss_price: number;
    take_profit_price: number;
  };
  financial_metrics: {
    max_loss_with_commissions: number;
    portfolio_risk_pct: number;
    expected_net_profit: number;
    net_reward_risk_ratio: number;
    round_trip_commission: number;
    commission_to_gross_profit_pct: number;
  };
  ai_thesis?: {
    source: string;
    lines: string[];
  };
  ai_advice?: AiAdvice;
  technical_analysis?: TechnicalAnalysisInfo;
  dual_gate?: DualGateInfo;
  earnings_info?: EarningsGuardInfo | null;
}

export type CandleInterval = "5m" | "15m" | "1h" | "1d";

export interface CandleData {
  time: string | number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface SmaPoint {
  time: string | number;
  value: number;
}

export interface CandleResponse {
  ticker: string;
  interval: string;
  candles: CandleData[];
  ema20_series?: SmaPoint[];
  sma50_series?: SmaPoint[];
  sma200_series: SmaPoint[];
  indicators: {
    price: number;
    ema_20?: number | null;
    sma_50?: number | null;
    sma_200: number | null;
    stoch_k: number;
    stoch_d: number;
    rsi_14?: number;
    adx: number;
    plus_di?: number;
    minus_di?: number;
    di_spread?: number;
    atr_14: number;
    rvol_20?: number;
    ret_1d_pct?: number;
    ret_5d_pct?: number;
    close_location_value?: number;
    candle_body_atr?: number;
    falling_knife?: boolean;
    short_term_bias?: string;
    quant_score?: number;
    expert_summary?: string;
    expert_criteria?: ExpertCriterion[];
    regime: string;
  };
  bracket_preview: {
    source: string;
    entry_price: number;
    stop_loss_price: number;
    take_profit_price: number;
    viable: boolean;
    reason?: string;
    order_sizing?: OpportunityItem["order_sizing"];
    financial_metrics?: OpportunityItem["financial_metrics"];
  };
  technical_analysis?: TechnicalAnalysisInfo | null;
  earnings_info?: EarningsGuardInfo | null;
  generated_at?: string;
}

export interface StartEngineRequest {
  execution_mode: "MANUAL" | "FULL_AUTO";
  session_duration_minutes: number | null;
}

export interface BacktestReport {
  summary?: {
    initial_capital_usd: number;
    final_equity_usd: number;
    net_profit_usd: number;
    total_return_pct: number;
    total_closed_trades: number;
    winning_trades: number;
    losing_trades: number;
    win_rate_pct: number;
    profit_factor: number;
    max_drawdown_usd: number;
    max_drawdown_pct: number;
    avg_trade_pnl_usd: number;
    avg_r_multiple: number;
    macro_vetoed_days?: number;
    macro_vetoed_signals?: number;
  };
  exit_reasons?: Record<string, number>;
  cluster_breakdown?: Record<
    string,
    {
      trades: number;
      wins: number;
      losses?: number;
      pnl: number;
      win_rate_pct: number;
    }
  >;
  archetype_breakdown?: Record<
    string,
    {
      trades: number;
      wins: number;
      losses: number;
      pnl: number;
      win_rate_pct: number;
    }
  >;
}

export interface CopilotMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  source?: string;
  latency_ms?: number;
  timestamp: string;
}

export interface CopilotQueryRequest {
  query: string;
  history?: { role: string; content: string }[];
  quick_action?: "overview" | "market" | "watchlist" | "readiness";
}

export interface CopilotQueryResponse {
  status: "DONE" | "FALLBACK" | "ERROR";
  source: string;
  reply: string;
  latency_ms: number;
  error?: string;
}

export interface ClusterHealthItem {
  cluster_id: string;
  sector_name: string;
  benchmark_etf: string;
  tickers_audited: number;
  advancing_count: number;
  advancing_pct: number;
  bullish_regime_count: number;
  oversold_Zone_count: number;
  falling_knives_count: number;
  avg_quant_score: number;
  avg_stoch_k: number;
  avg_ret_1d_pct: number;
  top_ticker: string;
  top_ticker_score: number;
  status_badge: string;
}

export interface NearTriggerItem {
  ticker: string;
  cluster_id: string;
  price: number;
  stoch_k: number;
  stoch_d: number;
  kd_spread: number;
  quant_score: number;
  market_regime: string;
  stage: string;
  audit_note: string;
}

export interface Subagent11ClusterAudit {
  subagent_id: string;
  subagent_name: string;
  status: string;
  audited_at: string;
  execution_latency_ms: number;
  total_assets_audited: number;
  clusters_audited: number;
  math_integrity: {
    valid_snapshots: number;
    anomalies_detected: number;
    integrity_score_pct: number;
    anomalies: any[];
  };
  audited_opportunities: any[];
  cluster_health_matrix: ClusterHealthItem[];
  near_triggers_radar: NearTriggerItem[];
  correlation_warnings: any[];
}

export interface ActivePositionDiagnostic {
  symbol: string;
  cluster_id: string;
  sector_name: string;
  sector_etf: string;
  qty: number;
  entry_price: number;
  entry_date: string;
  current_price: number;
  unrealized_pl_usd: number;
  unrealized_pl_pct: number;
  current_r_multiple: number;
  excursion_telemetry: {
    peak_price_since_entry: number;
    peak_date: string;
    mfe_r: number;
    mfe_total_usd: number;
    trough_price_since_entry: number;
    trough_date: string;
    mae_r: number;
    profit_giveback_pct: number;
    worst_single_day_drop_pct: number;
    worst_single_day_date: string | null;
  };
  realtime_variables: {
    ema_20: number;
    sma_50: number;
    sma_200: number;
    atr_14: number;
    stoch_k: number;
    stoch_d: number;
    rsi_14: number;
    plus_di: number;
    minus_di: number;
    di_spread: number;
    clv_daily: number;
    rvol_20: number;
    vwap_15m: number;
    above_vwap_15m: boolean;
    vwap_spread_pct: number;
    ema20_15m_slope_pct: number;
    sector_etf_ret_1d_pct: number;
    sector_etf_ret_5d_pct: number;
    relative_strength_vs_sector_1d: number;
    relative_strength_vs_sector_5d: number;
    vix_level: number;
    vix_roc_1d_pct: number;
  };
  regime_code: string;
  urgency: "HIGH" | "MEDIUM" | "LOW";
  action_required: boolean;
  headline: string;
  current_levels: {
    stop_loss_price: number | null;
    take_profit_price: number | null;
    max_loss_usd: number;
    target_profit_usd: number;
  };
  recommended_levels: {
    stop_loss_price: number | null;
    take_profit_price: number | null;
    max_loss_usd: number;
    target_profit_usd: number;
    risk_reduction_usd: number;
  };
  proposal_explanation: {
    why_proposed: string;
    action_summary: string;
    quantitative_evidence: string[];
    decision_helper_note: string;
  };
}

export interface DynamicAdjustmentAuditRecord {
  adjustment_id: string;
  timestamp: string;
  symbol: string;
  trigger_mode: string;
  regime_code: string;
  previous_levels: {
    stop_loss_price: number | null;
    take_profit_price: number | null;
  };
  new_levels: {
    stop_loss_price: number | null;
    take_profit_price: number | null;
  };
  headline: string;
  why_proposed: string;
  quantitative_evidence: string[];
  alpaca_execution?: any;
}

export interface Subagent12PositionGuardian {
  subagent_id: string;
  subagent_name: string;
  evaluated_at: string;
  execution_latency_ms: number;
  auto_adapt_enabled: boolean;
  global_market_pulse: {
    pulse_code: string;
    headline: string;
    spy_ret_1d_pct: number;
    qqq_ret_1d_pct: number;
    qqq_ret_5d_pct: number;
    soxx_ret_1d_pct: number;
    soxx_ret_5d_pct: number;
    vix_level: number;
    vix_roc_1d_pct: number;
    vix_roc_5d_pct: number;
    tnx_10y_yield: number;
  };
  active_positions_count: number;
  actions_pending_count: number;
  positions_diagnostics: ActivePositionDiagnostic[];
  recent_adjustments_audit_log: DynamicAdjustmentAuditRecord[];
}

export interface LiveAuditIntelligenceResponse {
  generated_at: string;
  auto_adapt_positions: boolean;
  subagent_11_cluster_audit: Subagent11ClusterAudit;
  subagent_12_position_guardian: Subagent12PositionGuardian;
  auto_executed_adjustments: DynamicAdjustmentAuditRecord[];
}
