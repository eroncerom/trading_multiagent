import type {
  BacktestReport,
  CandleInterval,
  CandleResponse,
  CopilotQueryRequest,
  CopilotQueryResponse,
  LiveAuditIntelligenceResponse,
  LiveSummary,
  MarketWatchItem,
  OpportunityItem,
  ScannerStatus,
  StartEngineRequest,
} from "@/types/trading";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText} ${body}`.trim());
  }
  return res.json() as Promise<T>;
}

export const api = {
  scannerStatus: () => http<ScannerStatus>("/scanner/status"),
  liveSummary: () => http<LiveSummary>("/portfolio/live-summary"),
  startEngine: (req: StartEngineRequest) =>
    http<{ status: ScannerStatus }>("/engine/start", {
      method: "POST",
      body: JSON.stringify(req),
    }),
  stopEngine: () => http<{ status: ScannerStatus }>("/engine/stop", { method: "POST" }),
  scanNow: (forceTest = false) =>
    http<{
      status: ScannerStatus;
      opportunities: OpportunityItem[];
      market_watch: MarketWatchItem[];
    }>(`/scanner/scan-now?force_test_signal=${forceTest}`, { method: "POST" }),
  listOpportunities: () =>
    http<{
      count: number;
      scanner_running: boolean;
      execution_mode: string;
      opportunities: OpportunityItem[];
      market_watch: MarketWatchItem[];
    }>("/scanner/opportunities"),
  getCandles: (ticker: string, bars = 100, interval: CandleInterval = "1d") =>
    http<CandleResponse>(`/market/candles/${ticker}?bars=${bars}&interval=${interval}`),
  approveOpportunity: (ticker: string) =>
    http<{ approved_ticker: string; execution: any; audit_record: any }>(
      `/scanner/approve/${ticker}`,
      { method: "POST" },
    ),
  dismissOpportunity: (ticker: string) =>
    http<{ status: string; ticker: string }>(`/scanner/opportunities/${ticker}`, {
      method: "DELETE",
    }),
  requestAiAdvice: (ticker: string) =>
    http<any>(`/scanner/opportunities/${ticker}/ai-advice`, { method: "POST" }),
  closePosition: (ticker: string) =>
    http<{ status: string; symbol: string }>(`/alpaca/close-position/${ticker}`, {
      method: "POST",
    }),
  adjustPositionLevels: (
    ticker: string,
    payload: {
      stop_loss_price?: number | null;
      take_profit_price?: number | null;
      allow_rr_override?: boolean;
    },
  ) =>
    http<{ status: string; symbol: string; adjusted?: Record<string, unknown> }>(
      `/alpaca/positions/${ticker}/adjust-levels`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    ),
  getAuditReports: () =>
    http<{ count: number; reports: any[] }>("/audit/reports"),
  getLiveAuditIntelligence: () =>
    http<LiveAuditIntelligenceResponse>("/audit/live-intelligence"),
  applyDynamicPositionAdjustment: (
    ticker: string,
    payload?: {
      stop_loss_price?: number | null;
      take_profit_price?: number | null;
      trigger_mode?: string;
    },
  ) =>
    http<any>(`/audit/positions/${ticker}/apply-dynamic-adjustment`, {
      method: "POST",
      body: JSON.stringify(payload ?? { trigger_mode: "MANUAL_1CLICK_CONFIRMED" }),
    }),
  toggleAutoAdaptPositions: (enabled: boolean) =>
    http<{ status: string; auto_adapt_positions: boolean; recent_adjustments_audit_log: any[] }>(
      "/audit/auto-adapt",
      {
        method: "POST",
        body: JSON.stringify({ enabled }),
      },
    ),
  runCriticalAudit: (autoApply = false) =>
    http<any>(`/audit/run?auto_apply_fixes=${autoApply}`, { method: "POST" }),
  getLatestBacktest: () => http<BacktestReport>("/backtest/latest"),
  runBacktest: () => http<BacktestReport>("/backtest/run", { method: "POST" }),
  applyAuditRecommendations: (auditId: string) =>
    http<any>(`/audit/apply-recommendations/${auditId}`, { method: "POST" }),
  copilotQuery: (req: CopilotQueryRequest) =>
    http<CopilotQueryResponse>("/copilot/query", {
      method: "POST",
      body: JSON.stringify(req),
    }),
  copilotBriefing: () => http<CopilotQueryResponse>("/copilot/briefing"),
  getIncubatorStatus: () =>
    http<{
      cluster_id: string;
      cluster_name: string;
      total_slots: number;
      used_slots: number;
      available_slots: number;
      tickers: string[];
      recent_hot_suggestions: Array<{ ticker: string; name: string; debut: string; sector: string }>;
      available_clusters: Array<{ id: string; name: string; count: number }>;
    }>("/scanner/incubator"),
  lookupTicker: (ticker: string) =>
    http<{
      valid: boolean;
      ticker: string;
      name?: string;
      price?: number;
      sector?: string;
      already_monitored?: boolean;
      cluster_id?: string | null;
      incubator_full?: boolean;
      incubator_slots_used?: number;
      incubator_tickers?: string[];
      message?: string;
    }>(`/scanner/lookup/${ticker}`),
  addTickerToIncubator: (ticker: string, replace_ticker?: string) =>
    http<{
      success: boolean;
      message: string;
      ticker?: string;
      used_slots?: number;
      total_slots?: number;
      tickers?: string[];
    }>("/scanner/incubator/add", {
      method: "POST",
      body: JSON.stringify({ ticker, replace_ticker }),
    }),
  removeTickerFromIncubator: (ticker: string) =>
    http<{
      success: boolean;
      message: string;
      ticker?: string;
      used_slots?: number;
      total_slots?: number;
      tickers?: string[];
    }>(`/scanner/incubator/${ticker}`, {
      method: "DELETE",
    }),
  graduateTickerFromIncubator: (ticker: string, target_cluster: string, replace_ticker: string) =>
    http<{
      success: boolean;
      message: string;
      graduated_ticker?: string;
      target_cluster?: string;
      replaced_ticker?: string;
    }>("/scanner/incubator/graduate", {
      method: "POST",
      body: JSON.stringify({ ticker, target_cluster, replace_ticker }),
    }),
};
