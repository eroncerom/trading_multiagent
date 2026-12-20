"use client";

import React from "react";
import clsx from "clsx";
import { ArrowLeft, Loader2, AlertTriangle, CheckCircle2, RefreshCw, CalendarClock, ShieldCheck } from "lucide-react";
import { CandlestickBracketChart } from "./CandlestickBracketChart";
import { OneClickExecutionCard } from "./OneClickExecutionCard";
import type { CandleInterval, CandleResponse, OpportunityItem, PositionItem } from "@/types/trading";

const TIMEFRAME_OPTIONS: { value: CandleInterval; label: string }[] = [
  { value: "5m", label: "5m" },
  { value: "15m", label: "15m" },
  { value: "1h", label: "1h" },
  { value: "1d", label: "1D" },
];

interface InstantActionViewProps {
  ticker: string;
  interval: CandleInterval;
  onIntervalChange: (interval: CandleInterval) => void;
  candleData: CandleResponse | null | undefined;
  isLoadingCandles: boolean;
  isFetchingCandles?: boolean;
  onRefreshCandles?: () => void;
  candlesError?: string | null;
  opportunity: OpportunityItem | undefined;
  activePosition?: PositionItem | null;
  totalAssets?: number;
  onBackToRadar: () => void;
  onApprove: (ticker: string) => void;
  onDismiss: (ticker: string) => void;
  onRequestAdvice: (ticker: string) => void;
  isApproving: boolean;
  isDismissing: boolean;
}

export function InstantActionView({
  ticker,
  interval,
  onIntervalChange,
  candleData,
  isLoadingCandles,
  isFetchingCandles,
  onRefreshCandles,
  candlesError,
  opportunity,
  activePosition,
  totalAssets,
  onBackToRadar,
  onApprove,
  onDismiss,
  onRequestAdvice,
  isApproving,
  isDismissing,
}: InstantActionViewProps) {
  const isLivePosition = Boolean(activePosition);
  const entryPrice =
    activePosition?.avg_entry_price ??
    opportunity?.entry_price ??
    candleData?.bracket_preview?.entry_price;
  const stopLossPrice =
    activePosition?.stop_loss_price ??
    opportunity?.order_sizing?.stop_loss_price ??
    candleData?.bracket_preview?.stop_loss_price ??
    undefined;
  const takeProfitPrice =
    activePosition?.take_profit_price ??
    opportunity?.order_sizing?.take_profit_price ??
    candleData?.bracket_preview?.take_profit_price ??
    undefined;
  const guardianSteps =
    isLivePosition && entryPrice && takeProfitPrice && takeProfitPrice > entryPrice
      ? {
          stage1Be: Number((entryPrice + (takeProfitPrice - entryPrice) * 0.5).toFixed(2)),
          stage2Trail: Number((entryPrice + (takeProfitPrice - entryPrice) * 0.7).toFixed(2)),
          stage3NearTp: Number((entryPrice + (takeProfitPrice - entryPrice) * 0.85).toFixed(2)),
        }
      : undefined;
  const earningsInfo = opportunity?.earnings_info ?? candleData?.earnings_info;
  const ind = candleData?.indicators;
  const tech = opportunity?.technical_analysis ?? candleData?.technical_analysis;
  const nearestSup = tech?.support_resistance?.nearest_support;
  const nearestRes = tech?.support_resistance?.nearest_resistance;
  const score = opportunity?.quant_score ?? ind?.quant_score ?? 50;
  const fallingKnife = opportunity?.falling_knife ?? ind?.falling_knife ?? false;
  const regime = opportunity?.market_regime ?? ind?.regime ?? "NEUTRAL";

  return (
    <div className="flex h-full flex-col gap-3">
      {/* Botón Volver y Cabecera Táctica del Gráfico */}
      <div className="flex items-center justify-between">
        <button
          onClick={onBackToRadar}
          className="flex items-center gap-1.5 text-xs font-semibold text-ink-soft hover:text-ink transition-colors"
        >
          <ArrowLeft className="h-4 w-4" /> Volver al Radar {totalAssets ? `(${totalAssets} Activos)` : ""}
        </button>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center rounded-lg border border-line bg-surface p-0.5">
            {TIMEFRAME_OPTIONS.map((tf) => (
              <button
                key={tf.value}
                type="button"
                onClick={() => onIntervalChange(tf.value)}
                className={clsx(
                  "rounded-md px-2 py-0.5 text-[10px] font-bold transition-colors",
                  interval === tf.value
                    ? "bg-scan text-white"
                    : "text-ink-soft hover:text-ink",
                )}
              >
                {tf.label}
              </button>
            ))}
          </div>

          {onRefreshCandles && (
            <button
              type="button"
              onClick={onRefreshCandles}
              title="Refrescar velas ahora"
              className="flex items-center gap-1 rounded-md border border-line bg-surface px-2 py-0.5 text-[10px] font-medium text-ink-soft hover:text-ink transition-colors"
            >
              <RefreshCw className={clsx("h-3 w-3", isFetchingCandles && "animate-spin text-scan")} />
              {candleData?.generated_at
                ? new Date(candleData.generated_at).toLocaleTimeString("es-ES", {
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })
                : "Auto 10s"}
            </button>
          )}

          <span className="text-xs font-bold text-ink">{ticker} · Estructura Corto Plazo</span>
          <span
            className={clsx(
              "num rounded-md px-2 py-0.5 text-[10px] font-bold",
              score >= 70 && "bg-buy-bg text-buy border border-emerald-200",
              score >= 50 && score < 70 && "bg-amber-50 text-amber-700 border border-amber-200",
              score < 50 && "bg-sell-bg text-sell border border-rose-200",
            )}
          >
            Score {score}/100
          </span>
          {activePosition && (
            <span className="flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[10px] font-bold text-emerald-800 border border-emerald-200">
              <ShieldCheck className="h-3 w-3 text-emerald-600" />
              POSICIÓN ABIERTA · {activePosition.qty} acc @ ${activePosition.avg_entry_price.toFixed(2)}
            </span>
          )}
          {earningsInfo?.next_earnings_date && (
            <span
              title={earningsInfo.reason ?? `Próximos resultados el ${earningsInfo.next_earnings_date}`}
              className={clsx(
                "flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold border",
                earningsInfo.blackout_active
                  ? "bg-rose-50 text-rose-700 border-rose-300"
                  : (earningsInfo.days_to_earnings ?? 99) <= 10
                    ? "bg-amber-50 text-amber-800 border-amber-200"
                    : "bg-slate-50 text-slate-600 border-slate-200",
              )}
            >
              <CalendarClock className="h-3 w-3" />
              {earningsInfo.blackout_active
                ? `VETO EARNINGS (${earningsInfo.next_earnings_date})`
                : `Earnings ${earningsInfo.next_earnings_date}${earningsInfo.days_to_earnings !== null ? ` (${earningsInfo.days_to_earnings}d)` : ""}`}
            </span>
          )}
          {fallingKnife && (
            <span className="flex items-center gap-1 rounded-full bg-sell-bg px-2.5 py-0.5 text-[10px] font-bold text-sell border border-rose-200">
              <AlertTriangle className="h-3 w-3" /> ROTURA BAJISTA / CUCHILLO CAYENDO
            </span>
          )}
          {opportunity && !fallingKnife && (
            <span className="animate-pulse rounded-full bg-buy-bg px-2 py-0.5 text-[10px] font-bold text-buy border border-emerald-200">
              ⚡ OPORTUNIDAD ACTIVA
            </span>
          )}
        </div>
      </div>

      {/* Gráfico TradingView Lightweight Charts con EMA20, SMA50 y SMA200 */}
      <div className="flex-1 min-h-[290px] rounded-xl border border-line bg-surface overflow-hidden shadow-sm relative">
        {isLoadingCandles && (
          <div className="absolute inset-0 flex items-center justify-center bg-white/80 z-10">
            <Loader2 className="h-6 w-6 animate-spin text-scan" />
          </div>
        )}
        {candleData?.candles && candleData.candles.length > 0 ? (
          <CandlestickBracketChart
            candles={candleData.candles}
            ema20Series={candleData.ema20_series || []}
            sma50Series={candleData.sma50_series || []}
            smaSeries={candleData.sma200_series || []}
            entryPrice={entryPrice}
            stopLossPrice={stopLossPrice}
            takeProfitPrice={takeProfitPrice}
            isLivePosition={isLivePosition}
            guardianSteps={guardianSteps}
            supportPrice={nearestSup?.price}
            supportTouches={nearestSup?.touches}
            resistancePrice={nearestRes?.price}
            resistanceTouches={nearestRes?.touches}
          />
        ) : candlesError ? (
          <div className="flex h-full flex-col items-center justify-center gap-1.5 px-4 text-center text-xs text-sell">
            <AlertTriangle className="h-5 w-5" />
            <span className="font-semibold">No se pudieron cargar las velas de {ticker}</span>
            <span className="text-[11px] text-ink-soft break-all">{candlesError}</span>
          </div>
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-ink-soft">
            Cargando velas históricas de {ticker}...
          </div>
        )}
      </div>

      {/* Tarjeta Ejecutiva de 1 Clic con IA Gemini o Diagnóstico Experto de Inspección */}
      {opportunity ? (
        <OneClickExecutionCard
          opp={opportunity}
          onApprove={onApprove}
          onDismiss={onDismiss}
          onRequestAdvice={onRequestAdvice}
          isApproving={isApproving}
          isDismissing={isDismissing}
        />
      ) : (
        <div
          className={clsx(
            "rounded-xl border p-3 text-xs flex flex-col gap-2",
            fallingKnife || regime.includes("BEARISH")
              ? "border-rose-200 bg-rose-50/50 text-ink"
              : "border-line bg-surface text-ink-soft",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              {fallingKnife || regime.includes("BEARISH") ? (
                <AlertTriangle className="h-4 w-4 text-sell shrink-0" />
              ) : (
                <CheckCircle2 className="h-4 w-4 text-scan shrink-0" />
              )}
              <span className="font-bold text-ink">
                Diagnóstico Experto Corto Plazo ({regime}):
              </span>
              <span className="text-ink">
                {ind?.expert_summary ||
                  `Entrada ref $${entryPrice?.toFixed(2)} · SL $${stopLossPrice?.toFixed(2)} · TP $${takeProfitPrice?.toFixed(2)}`}
              </span>
            </div>
            <span
              className={clsx(
                "shrink-0 rounded px-2 py-0.5 text-[10px] font-bold uppercase",
                fallingKnife || regime.includes("BEARISH")
                  ? "bg-sell-bg text-sell border border-rose-200"
                  : "bg-slate-100 text-ink-soft",
              )}
            >
              {fallingKnife
                ? "COMPRA BLOQUEADA (CUCHILLO CAYENDO)"
                : "SIN DISPARO ACTIVO"}
            </span>
          </div>

          {tech && (
            <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-line/70 bg-slate-50/70 px-2.5 py-1.5 text-[11px]">
              <span className="font-bold text-ink">Chequeo Técnico Chartista:</span>
              <span
                className={clsx(
                  "rounded-full px-2 py-0.5 text-[10px] font-bold uppercase",
                  tech.verdict === "APPROVE" && "bg-buy-bg text-buy border border-emerald-200",
                  tech.verdict === "WATCHLIST" && "bg-warn-bg text-warn border border-amber-200",
                  tech.verdict === "REJECT" && "bg-sell-bg text-sell border border-rose-200",
                )}
              >
                {tech.verdict} ({tech.confidence}%)
              </span>
              {tech.dow_trend?.trend_label && (
                <span className="rounded bg-white border border-line px-1.5 py-0.5 text-[10px] font-semibold text-ink">
                  {tech.dow_trend.trend_label}
                </span>
              )}
              {nearestSup && (
                <span className="num text-[10px] font-semibold text-teal-700">
                  Soporte ${nearestSup.price.toFixed(2)} ({nearestSup.touches}x)
                </span>
              )}
              {nearestRes && (
                <span className="num text-[10px] font-semibold text-amber-700">
                  · Resistencia ${nearestRes.price.toFixed(2)} ({nearestRes.touches}x)
                </span>
              )}
              {tech.bearish_pattern && (
                <span className="rounded bg-rose-50 border border-rose-200 px-1.5 py-0.5 text-[10px] font-bold text-sell">
                  ⚠ {tech.bearish_pattern.label}
                </span>
              )}
              {tech.candlesticks_1d?.primary_label && (
                <span className="rounded bg-white border border-line px-1.5 py-0.5 text-[10px] font-semibold text-ink">
                  🕯 {tech.candlesticks_1d.primary_label}
                </span>
              )}
              <span className="text-[10px] text-ink-soft">— {tech.headline}</span>
            </div>
          )}

          {ind?.expert_criteria && ind.expert_criteria.length > 0 && (
            <div className="grid grid-cols-2 gap-1.5 pt-1 text-[11px] md:grid-cols-3">
              {ind.expert_criteria.map((c, idx) => (
                <div
                  key={idx}
                  className={clsx(
                    "flex items-start gap-1.5 rounded border px-2 py-1",
                    c.passed
                      ? "border-emerald-200/80 bg-emerald-50/40 text-ink"
                      : "border-rose-200/80 bg-white/80 text-sell",
                  )}
                >
                  <span className="font-bold">{c.passed ? "✓" : "✗"}</span>
                  <div className="flex flex-col leading-tight">
                    <span className="font-semibold text-[10px]">{c.label}</span>
                    <span className="text-[10px] opacity-85">{c.detail}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
