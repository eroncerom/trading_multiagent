"use client";

import React from "react";
import clsx from "clsx";
import { CheckCircle2, XCircle, Sparkles, AlertTriangle, ShieldCheck, ExternalLink, RefreshCw } from "lucide-react";
import type { OpportunityItem } from "@/types/trading";

interface ExecutionCardProps {
  opp: OpportunityItem;
  onApprove: (ticker: string) => void;
  onDismiss: (ticker: string) => void;
  onRequestAdvice: (ticker: string) => void;
  isApproving: boolean;
  isDismissing: boolean;
}

export function OneClickExecutionCard({
  opp,
  onApprove,
  onDismiss,
  onRequestAdvice,
  isApproving,
  isDismissing,
}: ExecutionCardProps) {
  const sizing = opp.order_sizing ?? {
    shares_to_buy: (opp as any).shares ?? 0,
    total_capital_allocated: (opp as any).total_capital_allocated ?? 0,
    portfolio_allocation_pct: (opp as any).portfolio_allocation_pct ?? 0,
    stop_loss_price: (opp as any).stop_loss_price ?? (opp as any).provisional_stop_loss ?? 0,
    take_profit_price: (opp as any).take_profit_price ?? (opp as any).provisional_take_profit ?? 0,
  };
  const metrics = opp.financial_metrics ?? {
    net_reward_risk_ratio: (opp as any).net_reward_risk_ratio ?? 2.0,
    expected_net_profit: (opp as any).expected_net_profit ?? 0,
    max_loss_with_commissions: (opp as any).max_loss_with_commissions ?? 0,
    round_trip_commission: (opp as any).round_trip_commission ?? 0.70,
    commission_to_gross_profit_pct: (opp as any).commission_to_gross_profit_pct ?? 0,
  };
  const advice = opp.ai_advice;
  const tech = opp.technical_analysis;
  const dualGate = opp.dual_gate;

  const verdict = advice?.verdict;
  const isApprovedByAi = verdict === "APPROVE";
  const isCaution = verdict === "CAUTION";
  const isReject = verdict === "REJECT";
  const isTechApproved = tech?.verdict === "APPROVE";
  const isTechWatchlist = tech?.verdict === "WATCHLIST";
  const bestPattern = tech?.best_pattern;
  const bearishPattern = tech?.bearish_pattern;
  const dowTrend = tech?.dow_trend;
  const srZones = tech?.support_resistance;
  const candle1d = tech?.candlesticks_1d;

  return (
    <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4 shadow-sm">
      {/* Cabecera Ticker + Score Experto Corto Plazo + Sizing Rápido */}
      <div className="flex flex-col gap-1.5 border-b border-line pb-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-xl font-bold tracking-tight text-ink">{opp.ticker}</span>
            <span className="rounded-md bg-scan-bg px-2 py-0.5 text-xs font-semibold text-scan">
              {opp.market_regime}
            </span>
            {opp.quant_score != null && (
              <span
                className={clsx(
                  "num rounded-md px-2 py-0.5 text-xs font-bold",
                  opp.quant_score >= 70
                    ? "bg-buy-bg text-buy border border-emerald-200"
                    : "bg-amber-50 text-amber-700 border border-amber-200",
                )}
              >
                Score {opp.quant_score}/100
              </span>
            )}
            <span className="num text-xs font-semibold text-ink">
              Entrada ${opp.entry_price?.toFixed?.(2) ?? "0.00"}
            </span>
            {opp.plus_di != null && opp.minus_di != null && (
              <span className="num text-[11px] text-ink-soft">
                · +DI {opp.plus_di.toFixed(0)} / -DI {opp.minus_di.toFixed(0)} · RSI{" "}
                {(opp.rsi_14 ?? 50).toFixed(0)} · RVOL {(opp.rvol_20 ?? 1).toFixed(2)}x
              </span>
            )}
          </div>

          <div className="flex items-center gap-3">
            <div className="flex flex-col text-right">
              <span className="text-[10px] uppercase font-bold text-ink-soft">Posición</span>
              <span className="num text-xs font-bold text-ink">
                {sizing?.shares_to_buy ?? 0} acc · ${(sizing?.total_capital_allocated ?? 0).toFixed(2)} ({sizing?.portfolio_allocation_pct ?? 0}%)
              </span>
            </div>
            <div className="flex flex-col text-right">
              <span className="text-[10px] uppercase font-bold text-ink-soft">Riesgo / Beneficio</span>
              <span className="num text-xs font-semibold text-buy">
                1 : {(metrics?.net_reward_risk_ratio ?? 2).toFixed(2)} (+${(metrics?.expected_net_profit ?? 0).toFixed(2)})
              </span>
            </div>
          </div>
        </div>
        {opp.expert_summary && (
          <p className="text-[11px] font-medium text-ink-soft">{opp.expert_summary}</p>
        )}
      </div>

      {/* Semáforo Dual + Agente Técnico Defensivo (1D + 1H + Figuras Chartistas) */}
      {tech && (
        <div className="flex flex-col gap-1.5 rounded-lg border border-line/60 bg-slate-50/70 p-3">
          <div className="flex items-center justify-between flex-wrap gap-1.5">
            <div className="flex items-center gap-1.5 flex-wrap">
              <ShieldCheck className="h-4 w-4 text-buy" />
              <span className="text-xs font-bold text-ink">Agente Técnico Chartista (Tendencia + S/R + Figuras + Velas)</span>
              <span
                className={clsx(
                  "rounded-full px-2 py-0.5 text-[10px] font-bold uppercase",
                  isTechApproved && "bg-buy-bg text-buy border border-emerald-200",
                  isTechWatchlist && "bg-warn-bg text-warn border border-amber-200",
                  !isTechApproved && !isTechWatchlist && "bg-sell-bg text-sell border border-rose-200"
                )}
              >
                {tech.verdict} · {tech.confidence}%
              </span>
              {dowTrend?.trend_label && (
                <span
                  className={clsx(
                    "rounded-md px-2 py-0.5 text-[10px] font-bold border",
                    dowTrend.trend_direction === "UPTREND" && "bg-emerald-50 border-emerald-200 text-emerald-700",
                    dowTrend.trend_direction === "DOWNTREND" && "bg-rose-50 border-rose-200 text-rose-700",
                    dowTrend.trend_direction !== "UPTREND" &&
                      dowTrend.trend_direction !== "DOWNTREND" &&
                      "bg-blue-50 border-blue-200 text-blue-700"
                  )}
                >
                  {dowTrend.trend_label}
                </span>
              )}
              {bestPattern && (
                <span className="rounded-md bg-indigo-50 border border-indigo-200 px-2 py-0.5 text-[10px] font-bold text-indigo-700">
                  {bestPattern.label} ({bestPattern.status})
                </span>
              )}
              {bearishPattern && (
                <span className="rounded-md bg-rose-50 border border-rose-200 px-2 py-0.5 text-[10px] font-bold text-sell">
                  ⚠ {bearishPattern.label} ({bearishPattern.status})
                </span>
              )}
              {candle1d?.primary_label && (
                <span
                  className={clsx(
                    "rounded-md px-2 py-0.5 text-[10px] font-bold border",
                    candle1d.bias === "BULLISH"
                      ? "bg-teal-50 border-teal-200 text-teal-800"
                      : "bg-rose-50 border-rose-200 text-sell"
                  )}
                >
                  🕯 {candle1d.primary_label}
                </span>
              )}
            </div>
            {dualGate && (
              <span
                className={clsx(
                  "rounded-full px-2 py-0.5 text-[10px] font-bold uppercase",
                  dualGate.passed
                    ? "bg-emerald-100 text-emerald-800 border border-emerald-300"
                    : "bg-amber-100 text-amber-800 border border-amber-300"
                )}
              >
                Doble Filtro: {dualGate.passed ? "APROBADO (2/2)" : dualGate.status}
              </span>
            )}
          </div>
          <p className="text-[11px] font-medium text-ink-soft">{tech.headline}</p>
          {(srZones?.nearest_support || srZones?.nearest_resistance) && (
            <div className="flex flex-wrap gap-3 text-[11px] text-ink-soft num">
              {srZones.nearest_support && (
                <span>
                  Soporte Clave:{" "}
                  <strong className="text-teal-700">
                    ${srZones.nearest_support.price.toFixed(2)} ({srZones.nearest_support.touches}x
                    {srZones.nearest_support.polarity_flip ? " · polaridad R→S" : ""})
                  </strong>
                </span>
              )}
              {srZones.nearest_resistance && (
                <span>
                  Resistencia Clave:{" "}
                  <strong className="text-amber-700">
                    ${srZones.nearest_resistance.price.toFixed(2)} ({srZones.nearest_resistance.touches}x)
                  </strong>
                </span>
              )}
            </div>
          )}
          {bestPattern && (
            <div className="flex flex-wrap gap-3 text-[11px] text-ink-soft num">
              <span>Neckline: <strong className="text-ink">${bestPattern.neckline.toFixed(2)}</strong></span>
              <span>Objetivo: <strong className="text-buy">${bestPattern.projected_target.toFixed(2)}</strong></span>
              <span>Invalidación: <strong className="text-sell">${bestPattern.invalidation_price.toFixed(2)}</strong></span>
              <span>RVOL: <strong className="text-ink">{bestPattern.breakout_rvol.toFixed(2)}x</strong></span>
            </div>
          )}
        </div>
      )}

      {/* Dictamen del Asesor IA Gemini */}
      <div className="flex flex-col gap-1.5 rounded-lg border border-line/60 bg-slate-50/70 p-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <Sparkles className="h-4 w-4 text-scan" />
            <span className="text-xs font-bold text-ink">Asesor Financiero IA (Gemini 2.5 Flash)</span>
            {advice?.status === "DONE" && (
              <span
                className={clsx(
                  "rounded-full px-2 py-0.5 text-[10px] font-bold uppercase",
                  isApprovedByAi && "bg-buy-bg text-buy border border-emerald-200",
                  isCaution && "bg-warn-bg text-warn border border-amber-200",
                  isReject && "bg-sell-bg text-sell border border-rose-200"
                )}
              >
                {advice.verdict} · {advice.confidence}% Confianza
              </span>
            )}
            {advice?.status === "PENDING" && (
              <span className="flex items-center gap-1 text-[11px] text-scan animate-pulse font-medium">
                <RefreshCw className="h-3 w-3 animate-spin" /> Analizando noticias y contexto...
              </span>
            )}
          </div>

          <button
            onClick={() => onRequestAdvice(opp.ticker)}
            className="flex items-center gap-1 text-[11px] font-medium text-scan hover:underline"
          >
            <RefreshCw className="h-3 w-3" /> Reanalizar
          </button>
        </div>

        {advice?.status === "DONE" && (
          <div className="flex flex-col gap-1 text-xs">
            <p className="font-semibold text-ink leading-snug">{advice.headline}</p>
            {advice.rationale && advice.rationale.length > 0 && (
              <ul className="list-inside list-disc text-ink-soft space-y-0.5 text-[11px]">
                {advice.rationale.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            )}
            {advice.key_risks && advice.key_risks.length > 0 && (
              <div className="mt-1 flex items-start gap-1 rounded bg-rose-50/60 p-1.5 text-[11px] text-sell">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                <span><strong>Riesgos detectados:</strong> {advice.key_risks.join(" · ")}</span>
              </div>
            )}
            {advice.sources && advice.sources.length > 0 && (
              <div className="mt-0.5 flex flex-wrap gap-2 text-[10px] text-ink-soft">
                <span className="font-semibold">Fuentes:</span>
                {advice.sources.slice(0, 3).map((s, idx) => (
                  <a
                    key={idx}
                    href={s.uri}
                    target="_blank"
                    rel="noreferrer"
                    className="flex items-center gap-0.5 text-scan hover:underline"
                  >
                    {s.title || "Noticia"} <ExternalLink className="h-2.5 w-2.5" />
                  </a>
                ))}
              </div>
            )}
          </div>
        )}

        {(!advice || advice.status === "UNAVAILABLE") && (
          <div className="text-xs text-ink-soft">
            {opp.ai_thesis?.lines ? (
              <div className="space-y-0.5 text-[11px]">
                {opp.ai_thesis.lines.map((l, i) => (
                  <p key={i}>• {l}</p>
                ))}
              </div>
            ) : (
              <p>Esperando análisis cualitativo...</p>
            )}
          </div>
        )}
      </div>

      {/* Sizing y Botonera 1-Clic (< 3 Segundos) */}
      <div className="flex items-center justify-between gap-3 pt-1">
        <div className="flex items-center gap-4 text-xs">
          <div className="flex flex-col">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Stop Loss (-1.5xATR)</span>
            <span className="num font-bold text-sell">
              ${(sizing?.stop_loss_price ?? 0).toFixed(2)} (-${(metrics?.max_loss_with_commissions ?? 0).toFixed(2)})
            </span>
          </div>
          <div className="flex flex-col">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Take Profit (+2R)</span>
            <span className="num font-bold text-buy">
              ${(sizing?.take_profit_price ?? 0).toFixed(2)} (+${(metrics?.expected_net_profit ?? 0).toFixed(2)})
            </span>
          </div>
          <div className="flex flex-col">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Comisión Est.</span>
            <span className="num font-medium text-ink-soft">
              ${(metrics?.round_trip_commission ?? 0).toFixed(2)} ({(metrics?.commission_to_gross_profit_pct ?? 0).toFixed(1)}%)
            </span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => onDismiss(opp.ticker)}
            disabled={isDismissing || isApproving}
            className="flex h-10 items-center gap-1.5 rounded-lg border border-line bg-white px-3 text-xs font-semibold text-ink-soft transition-colors hover:bg-slate-50 hover:text-sell disabled:opacity-50"
          >
            <XCircle className="h-4 w-4" /> Descartar
          </button>

          <button
            onClick={() => onApprove(opp.ticker)}
            disabled={isApproving || isDismissing}
            className="flex h-10 items-center gap-2 rounded-lg bg-buy-bg px-5 text-sm font-bold text-buy ring-1 ring-emerald-200 transition-all hover:bg-emerald-100 hover:shadow-sm active:scale-95 disabled:opacity-50"
          >
            <CheckCircle2 className="h-4 w-4" /> EJECUTAR ORDEN BRACKET
          </button>
        </div>
      </div>
    </div>
  );
}
