"use client";

import { Activity, ShieldAlert, ShieldCheck, AlertTriangle, Wifi, WifiOff, Sparkles, Volume2, VolumeX, Moon, Sun, Search } from "lucide-react";
import clsx from "clsx";
import { EngineSessionController } from "./EngineSessionController";
import { GlobalMarketClocks } from "./GlobalMarketClocks";
import { LivePortfolioStrip } from "./LivePortfolioStrip";
import { useLiveSummary, useScannerStatus } from "@/hooks/useTradingData";
import { useDeskTheme } from "@/hooks/useDeskTheme";

interface TopHeaderBarProps {
  onOpenCopilot?: () => void;
  onOpenCommandPalette?: () => void;
  wsConnected?: boolean;
  alpacaStreamConnected?: boolean;
  soundEnabled?: boolean;
  onToggleSound?: () => void;
}

export function TopHeaderBar({
  onOpenCopilot,
  onOpenCommandPalette,
  wsConnected = false,
  alpacaStreamConnected = false,
  soundEnabled = true,
  onToggleSound,
}: TopHeaderBarProps = {}) {
  const { isDark, toggleTheme } = useDeskTheme();
  const statusQ = useScannerStatus();
  const summaryQ = useLiveSummary();
  const offline = statusQ.isError && summaryQ.isError;
  const status = statusQ.data;
  const macro = status?.macro_regime || summaryQ.data?.macro_regime;

  const isLockdown = macro?.status === "RISK_OFF_LOCKDOWN";
  const isCaution = macro?.status === "CAUTION";
  const spyChg = macro?.spy?.daily_change_pct ?? 0;
  const qqqChg = macro?.qqq?.daily_change_pct ?? 0;
  const breadthPct = macro?.market_breadth?.advancing_pct ?? 50;

  return (
    <header className="flex h-[88px] shrink-0 items-center justify-between gap-3 border-b border-line bg-surface px-4">
      <div className="flex items-center gap-3">
        <div className="flex items-center gap-2.5">
          <div className="relative flex h-9 w-9 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-white/10 shadow-md">
            <img src="/app-icon.jpg" alt="Antigravity Logo" className="h-full w-full object-cover" />
          </div>
          <div className="flex flex-col leading-tight">
            <span className="text-sm font-bold tracking-tight">Quant Center</span>
            <span className="flex items-center gap-1 text-[10px] font-medium text-ink-soft">
              <span
                className={clsx(
                  "h-1.5 w-1.5 rounded-full",
                  offline ? "bg-sell" : status?.is_scanning_now ? "scan-dot bg-scan" : status?.running ? "bg-buy" : "bg-slate-300",
                )}
              />
              {offline ? "motor sin conexión" : status?.running ? `escaneando cada ${status.interval_seconds}s` : "motor detenido"}
              {!offline && (
                <span
                  title={
                    wsConnected && alpacaStreamConnected
                      ? "WebSocket /ws/live + Alpaca TradingStream (fills en tiempo real <100ms)"
                      : wsConnected
                        ? "Streaming en tiempo real vía WebSocket /ws/live (Alpaca Stream en espera)"
                        : "Fallback HTTP polling"
                  }
                  className={clsx(
                    "ml-1 inline-flex items-center gap-0.5 rounded px-1 py-0.2 text-[9px] font-bold uppercase tracking-wide",
                    wsConnected
                      ? "bg-emerald-50 text-emerald-700 border border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800"
                      : "bg-slate-100 text-slate-500 border border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700",
                  )}
                >
                  {wsConnected ? <Wifi className="h-2.5 w-2.5" /> : <WifiOff className="h-2.5 w-2.5" />}
                  {wsConnected && alpacaStreamConnected ? "WS · STREAM" : wsConnected ? "WS" : "HTTP"}
                </span>
              )}
            </span>
          </div>
        </div>
        <EngineSessionController status={status} updatedAt={statusQ.dataUpdatedAt} />

        {macro && (
          <div
            title={macro.reason}
            className={clsx(
              "hidden xl:flex flex-col justify-center rounded-lg border px-2.5 py-1 text-[10px] transition-colors",
              isLockdown
                ? "border-rose-300 bg-rose-50/90 text-rose-800"
                : isCaution
                  ? "border-amber-300 bg-amber-50/90 text-amber-800"
                  : "border-emerald-200 bg-emerald-50/70 text-emerald-800",
            )}
          >
            <div className="flex items-center gap-1.5 font-bold">
              {isLockdown ? (
                <ShieldAlert className="h-3.5 w-3.5 text-rose-600" />
              ) : isCaution ? (
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              ) : (
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
              )}
              <span>
                {isLockdown
                  ? "RÉGIMEN: VETO MACRO"
                  : isCaution
                    ? "RÉGIMEN: PRECAUCIÓN"
                    : "RÉGIMEN: RISK-ON"}
              </span>
              {macro.vetoed_opportunities_count > 0 && (
                <span className="rounded bg-rose-200/80 px-1 py-0.2 text-[9px] font-extrabold text-rose-900">
                  {macro.vetoed_opportunities_count} vetadas
                </span>
              )}
            </div>
            <div className="mt-0.5 flex items-center gap-2 font-mono text-[9.5px] opacity-90">
              <span>
                SPY {spyChg >= 0 ? `+${spyChg.toFixed(2)}%` : `${spyChg.toFixed(2)}%`}
              </span>
              <span>·</span>
              <span>
                QQQ {qqqChg >= 0 ? `+${qqqChg.toFixed(2)}%` : `${qqqChg.toFixed(2)}%`}
              </span>
              <span>·</span>
              <span>Amp {breadthPct.toFixed(0)}%</span>
            </div>
          </div>
        )}

        {onOpenCommandPalette && (
          <button
            type="button"
            onClick={onOpenCommandPalette}
            title="Buscador rápido de activos y comandos (Ctrl+K)"
            className="hidden md:flex items-center gap-1.5 rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-soft hover:border-scan hover:text-ink transition-colors cursor-pointer"
          >
            <Search className="h-3.5 w-3.5" />
            <span className="text-[11px]">Buscar</span>
            <kbd className="rounded border border-line bg-slate-50 px-1 py-0.2 font-mono text-[9.5px] font-bold text-ink-soft">
              Ctrl K
            </kbd>
          </button>
        )}

        <button
          type="button"
          onClick={toggleTheme}
          title={isDark ? "Cambiar a Modo Claro" : "Cambiar a Modo Oscuro Institucional"}
          className="hidden sm:flex items-center justify-center rounded-lg border border-line bg-surface p-1.5 text-ink-soft hover:bg-slate-50 hover:text-ink transition-colors cursor-pointer"
        >
          {isDark ? <Sun className="h-3.5 w-3.5 text-amber-400" /> : <Moon className="h-3.5 w-3.5 text-indigo-600" />}
        </button>

        {onToggleSound && (
          <button
            type="button"
            onClick={onToggleSound}
            title={soundEnabled ? "Silenciar alertas sonoras de mesa" : "Activar alertas sonoras de mesa"}
            className="hidden sm:flex items-center justify-center rounded-lg border border-line bg-surface p-1.5 text-ink-soft hover:bg-slate-50 hover:text-ink transition-colors cursor-pointer"
          >
            {soundEnabled ? <Volume2 className="h-3.5 w-3.5 text-emerald-600" /> : <VolumeX className="h-3.5 w-3.5 text-slate-400" />}
          </button>
        )}

        {onOpenCopilot && (
          <button
            onClick={onOpenCopilot}
            className="hidden sm:flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50/80 px-2.5 py-1.5 text-xs font-semibold text-indigo-700 shadow-2xs hover:bg-indigo-100 hover:border-indigo-300 transition-all cursor-pointer dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300"
            title="Abrir Copilot Táctico"
          >
            <Sparkles className="h-3.5 w-3.5 text-indigo-600 dark:text-indigo-400" />
            <span>Copilot IA</span>
          </button>
        )}
      </div>
      <GlobalMarketClocks />
      <LivePortfolioStrip summary={summaryQ.data} status={status} error={summaryQ.isError} />
    </header>
  );
}
