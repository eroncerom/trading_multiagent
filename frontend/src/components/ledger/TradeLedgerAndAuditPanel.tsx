"use client";

import React, { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity,
  AlertOctagon,
  ArrowRight,
  BarChart3,
  Check,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  FileText,
  Layers,
  LineChart,
  Lock,
  Play,
  Radar,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuditReports, useLatestBacktest, useLiveAuditIntelligence } from "@/hooks/useTradingData";
import type { ActivePositionDiagnostic, LiveSummary } from "@/types/trading";

export type LedgerTab = "ACTIVE" | "HISTORY" | "AUDIT" | "ANALYTICS";

interface LedgerProps {
  summary: LiveSummary | undefined;
  onSelectPosition?: (ticker: string) => void;
  requestedTab?: { tab: LedgerTab; nonce: number } | null;
}

export function TradeLedgerAndAuditPanel({ summary, onSelectPosition, requestedTab }: LedgerProps) {
  const qc = useQueryClient();
  const [tab, setTab] = useState<LedgerTab>("ACTIVE");
  const [auditSubView, setAuditSubView] = useState<"GUARDIAN" | "CLUSTERS" | "LOG">("GUARDIAN");
  const [confirmingDiag, setConfirmingDiag] = useState<ActivePositionDiagnostic | null>(null);
  const [expandedLogId, setExpandedLogId] = useState<string | null>(null);
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editSlInput, setEditSlInput] = useState<string>("");
  const [editTpInput, setEditTpInput] = useState<string>("");
  const [editError, setEditError] = useState<string | null>(null);

  useEffect(() => {
    if (requestedTab?.tab) {
      setTab(requestedTab.tab);
    }
  }, [requestedTab]);

  const activePositions = summary?.active_positions || [];
  const closedTrades = summary?.closed_trades || [];
  const auditQ = useAuditReports();
  const liveIntelQ = useLiveAuditIntelligence();
  const backtestQ = useLatestBacktest(tab === "ANALYTICS");

  const runBacktestMutation = useMutation({
    mutationFn: () => api.runBacktest(),
    onSuccess: (data) => {
      qc.setQueryData(["latest-backtest"], data);
    },
  });

  const handleExportCsv = () => {
    if (!closedTrades.length) return;
    const headers = [
      "trade_id",
      "ticker",
      "shares",
      "entry_price",
      "exit_price",
      "exit_reason",
      "opened_at",
      "closed_at",
      "realized_pnl_usd",
      "realized_pnl_pct",
      "execution_mode",
    ];
    const rows = closedTrades.map((t) =>
      [
        t.trade_id,
        t.ticker,
        t.shares,
        t.entry_price,
        t.exit_price,
        t.exit_reason,
        t.opened_at,
        t.closed_at,
        t.realized_pnl_usd,
        t.realized_pnl_pct,
        t.execution_mode,
      ]
        .map((v) => `"${String(v ?? "").replace(/"/g, '""')}"`)
        .join(","),
    );
    const csv = [headers.join(","), ...rows].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `quant_trades_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const liveIntel = liveIntelQ.data;
  const sub11 = liveIntel?.subagent_11_cluster_audit;
  const sub12 = liveIntel?.subagent_12_position_guardian;
  const autoAdaptEnabled = liveIntel?.auto_adapt_positions ?? false;

  const posDiagBySymbol: Record<string, ActivePositionDiagnostic> = {};
  for (const d of sub12?.positions_diagnostics || []) {
    posDiagBySymbol[d.symbol] = d;
  }

  const pendingActionsCount = sub12?.actions_pending_count ?? 0;
  const auditLogs = sub12?.recent_adjustments_audit_log || [];

  const panicCloseMutation = useMutation({
    mutationFn: (ticker: string) => api.closePosition(ticker),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["live-summary"] });
      qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
    },
  });

  const runAuditMutation = useMutation({
    mutationFn: (autoApply: boolean) => api.runCriticalAudit(autoApply),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["audit-reports"] });
      qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
      qc.invalidateQueries({ queryKey: ["scanner-status"] });
    },
  });

  const applyDynamicAdjMutation = useMutation({
    mutationFn: (diag: ActivePositionDiagnostic) =>
      api.applyDynamicPositionAdjustment(diag.symbol, {
        stop_loss_price: diag.recommended_levels.stop_loss_price,
        take_profit_price: diag.recommended_levels.take_profit_price,
        trigger_mode: "MANUAL_1CLICK_CONFIRMED",
      }),
    onSuccess: () => {
      setConfirmingDiag(null);
      qc.invalidateQueries({ queryKey: ["live-summary"] });
      qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
      qc.invalidateQueries({ queryKey: ["audit-reports"] });
    },
  });

  const toggleAutoAdaptMutation = useMutation({
    mutationFn: (enabled: boolean) => api.toggleAutoAdaptPositions(enabled),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
      qc.invalidateQueries({ queryKey: ["live-summary"] });
    },
  });

  const quickAdjustLevelsMutation = useMutation({
    mutationFn: (vars: { ticker: string; stop_loss_price?: number | null; take_profit_price?: number | null }) =>
      api.adjustPositionLevels(vars.ticker, {
        stop_loss_price: vars.stop_loss_price,
        take_profit_price: vars.take_profit_price,
      }),
    onSuccess: () => {
      setEditingSymbol(null);
      setEditError(null);
      qc.invalidateQueries({ queryKey: ["live-summary"] });
      qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
    },
    onError: (err: unknown) => {
      setEditError(err instanceof Error ? err.message : "Error ajustando niveles OCO en Alpaca.");
    },
  });

  const handlePanicClose = (symbol: string) => {
    if (
      window.confirm(
        `¿Cerrar posición INMEDIATAMENTE en ${symbol} a precio de mercado y cancelar salidas OCO?`
      )
    ) {
      panicCloseMutation.mutate(symbol);
    }
  };

  // Curva de equidad sparkline SVG simple
  const equityPoints = summary?.performance?.equity_curve || [];
  const minEq = equityPoints.length ? Math.min(...equityPoints.map((p) => p.equity)) : 5000;
  const maxEq = equityPoints.length ? Math.max(...equityPoints.map((p) => p.equity)) : 5000;
  const range = maxEq - minEq || 1;
  const sparklineCoords = equityPoints
    .map((p, idx) => {
      const x = (idx / Math.max(1, equityPoints.length - 1)) * 100;
      const y = 28 - ((p.equity - minEq) / range) * 22;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  return (
    <div className="relative flex h-full flex-col rounded-xl border border-line bg-surface overflow-hidden shadow-sm">
      {/* Pestañas Superiores */}
      <div className="flex items-center border-b border-line bg-slate-50/50 px-2 pt-2 gap-1 text-xs font-semibold">
        <button
          onClick={() => setTab("ACTIVE")}
          className={clsx(
            "flex items-center gap-1.5 rounded-t-lg px-3 py-2 transition-colors border-b-2",
            tab === "ACTIVE"
              ? "border-scan bg-white text-scan font-bold shadow-sm"
              : "border-transparent text-ink-soft hover:text-ink"
          )}
        >
          Posiciones OCO
          <span className="rounded-full bg-slate-100 px-1.5 py-0.2 text-[10px] font-bold text-ink">
            {activePositions.length}
          </span>
        </button>

        <button
          onClick={() => setTab("HISTORY")}
          className={clsx(
            "flex items-center gap-1.5 rounded-t-lg px-3 py-2 transition-colors border-b-2",
            tab === "HISTORY"
              ? "border-scan bg-white text-scan font-bold shadow-sm"
              : "border-transparent text-ink-soft hover:text-ink"
          )}
        >
          Historial Cerrado
          <span className="rounded-full bg-slate-100 px-1.5 py-0.2 text-[10px] font-bold text-ink">
            {closedTrades.length}
          </span>
        </button>

        <button
          onClick={() => setTab("AUDIT")}
          className={clsx(
            "flex items-center gap-1.5 rounded-t-lg px-3 py-2 transition-colors border-b-2",
            tab === "AUDIT"
              ? "border-scan bg-white text-scan font-bold shadow-sm"
              : "border-transparent text-ink-soft hover:text-ink"
          )}
        >
          Auditor Crítico
          {pendingActionsCount > 0 ? (
            <span className="flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-500 px-1 text-[10px] font-bold text-white animate-pulse">
              {pendingActionsCount}
            </span>
          ) : (
            <span className="h-2 w-2 rounded-full bg-buy" />
          )}
        </button>

        <button
          onClick={() => setTab("ANALYTICS")}
          className={clsx(
            "flex items-center gap-1 rounded-t-lg px-2.5 py-2 transition-colors border-b-2",
            tab === "ANALYTICS"
              ? "border-scan bg-white text-scan font-bold shadow-sm"
              : "border-transparent text-ink-soft hover:text-ink"
          )}
          title="Tear Sheet en vivo, Backtest 3 Años y Exportación CSV"
        >
          <BarChart3 className="h-3.5 w-3.5" />
          <span>Analítica</span>
        </button>
      </div>

      {/* Contenido de la Pestaña */}
      <div className="flex-1 overflow-auto p-3">
        {tab === "ACTIVE" &&
          (activePositions.length > 0 ? (
            <div className="flex flex-col gap-2.5">
              {activePositions.map((p) => {
                const isProfitable = p.unrealized_pl >= 0;
                const progress = p.sl_to_tp_progress_pct ?? 50;
                const diag = posDiagBySymbol[p.symbol];
                const bePlusSl = Number((p.avg_entry_price + 5.0 / Math.max(1, p.qty)).toFixed(2));
                const canMoveToBePlus =
                  p.current_price > bePlusSl + 0.05 &&
                  (p.stop_loss_price === null || p.stop_loss_price < bePlusSl - 0.04);
                const isEditing = editingSymbol === p.symbol;

                return (
                  <div
                    key={p.symbol}
                    className="flex flex-col gap-2 rounded-lg border border-line bg-slate-50/50 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between gap-1">
                      <button
                        type="button"
                        onClick={() => onSelectPosition?.(p.symbol)}
                        className="group flex items-center gap-1.5 text-left cursor-pointer"
                        title={`Abrir gráfico OCO en vivo de ${p.symbol}`}
                      >
                        <span className="font-bold text-sm text-ink group-hover:text-scan transition-colors">
                          {p.symbol}
                        </span>
                        <LineChart className="h-3.5 w-3.5 text-slate-400 group-hover:text-scan transition-colors" />
                        <span className="num text-ink-soft">
                          {p.qty} acc @ ${p.avg_entry_price.toFixed(2)}
                        </span>
                      </button>

                      <div className="flex items-center gap-1.5">
                        <span
                          className={clsx(
                            "num font-bold",
                            isProfitable ? "text-buy" : "text-sell"
                          )}
                        >
                          {isProfitable ? "+" : ""}${p.unrealized_pl.toFixed(2)} (
                          {p.unrealized_plpc.toFixed(2)}%)
                        </span>

                        <button
                          onClick={() => handlePanicClose(p.symbol)}
                          disabled={panicCloseMutation.isPending}
                          className="flex items-center gap-1 rounded bg-rose-50 px-2 py-1 text-[11px] font-bold text-sell ring-1 ring-rose-200 hover:bg-rose-100 transition-colors disabled:opacity-50"
                          title="Cierre de Pánico Inmediato a Mercado"
                        >
                          <AlertOctagon className="h-3 w-3" /> Panic Close
                        </button>
                      </div>
                    </div>

                    {/* Barra rápida de acciones OCO (1-Clic Breakeven+ y Edición SL/TP) */}
                    <div className="flex flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        disabled={!canMoveToBePlus || quickAdjustLevelsMutation.isPending}
                        onClick={() => {
                          setEditError(null);
                          quickAdjustLevelsMutation.mutate({
                            ticker: p.symbol,
                            stop_loss_price: bePlusSl,
                            take_profit_price: p.take_profit_price,
                          });
                        }}
                        title={
                          canMoveToBePlus
                            ? `Subir Stop Loss en Alpaca a Breakeven+ ($${bePlusSl.toFixed(2)})`
                            : `Disponible cuando el precio supere $${(bePlusSl + 0.05).toFixed(2)} y el SL siga por debajo`
                        }
                        className="flex items-center gap-1 rounded border border-emerald-200 bg-emerald-50/80 px-2 py-0.5 text-[10px] font-bold text-emerald-800 hover:bg-emerald-100 transition-colors disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
                      >
                        <Lock className="h-2.5 w-2.5" /> Breakeven+ (${bePlusSl.toFixed(2)})
                      </button>

                      <button
                        type="button"
                        onClick={() => {
                          if (isEditing) {
                            setEditingSymbol(null);
                            setEditError(null);
                          } else {
                            setEditingSymbol(p.symbol);
                            setEditSlInput(p.stop_loss_price ? p.stop_loss_price.toFixed(2) : "");
                            setEditTpInput(p.take_profit_price ? p.take_profit_price.toFixed(2) : "");
                            setEditError(null);
                          }
                        }}
                        className="flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold text-ink-soft hover:border-scan hover:text-scan transition-colors cursor-pointer"
                      >
                        <SlidersHorizontal className="h-2.5 w-2.5" /> {isEditing ? "Cancelar" : "Editar SL/TP"}
                      </button>
                    </div>

                    {isEditing && (
                      <div className="flex flex-col gap-1.5 rounded-md border border-blue-200 bg-blue-50/40 p-2 text-[11px]">
                        <div className="grid grid-cols-2 gap-2">
                          <label className="flex flex-col gap-0.5">
                            <span className="text-[10px] font-semibold text-sell">Stop Loss ($)</span>
                            <input
                              type="number"
                              step="0.01"
                              value={editSlInput}
                              onChange={(e) => setEditSlInput(e.target.value)}
                              className="num rounded border border-slate-300 bg-white px-2 py-1 text-xs text-ink"
                            />
                          </label>
                          <label className="flex flex-col gap-0.5">
                            <span className="text-[10px] font-semibold text-buy">Take Profit ($)</span>
                            <input
                              type="number"
                              step="0.01"
                              value={editTpInput}
                              onChange={(e) => setEditTpInput(e.target.value)}
                              className="num rounded border border-slate-300 bg-white px-2 py-1 text-xs text-ink"
                            />
                          </label>
                        </div>
                        {editError && (
                          <div className="rounded bg-rose-50 px-2 py-1 text-[10px] font-medium text-rose-700 border border-rose-200">
                            {editError}
                          </div>
                        )}
                        <div className="flex justify-end gap-1.5">
                          <button
                            type="button"
                            disabled={quickAdjustLevelsMutation.isPending}
                            onClick={() => {
                              const parsedSl = editSlInput.trim() ? Number(editSlInput) : null;
                              const parsedTp = editTpInput.trim() ? Number(editTpInput) : null;
                              if ((parsedSl !== null && isNaN(parsedSl)) || (parsedTp !== null && isNaN(parsedTp))) {
                                setEditError("Introduce precios numéricos válidos.");
                                return;
                              }
                              setEditError(null);
                              quickAdjustLevelsMutation.mutate({
                                ticker: p.symbol,
                                stop_loss_price: parsedSl,
                                take_profit_price: parsedTp,
                              });
                            }}
                            className="flex items-center gap-1 rounded bg-scan px-2.5 py-1 text-[10px] font-bold text-white hover:bg-blue-700 disabled:opacity-50 cursor-pointer"
                          >
                            <Check className="h-3 w-3" /> Aplicar OCO en Alpaca
                          </button>
                        </div>
                      </div>
                    )}

                    {/* Termómetro Horizontal: SL [Rojo] <--- ● ---> TP [Verde] */}
                    <div className="flex flex-col gap-1">
                      <div className="flex items-center justify-between text-[10px] text-ink-soft font-medium">
                        <span className="text-sell font-semibold">
                          SL ${p.stop_loss_price?.toFixed(2) ?? "—"}
                        </span>
                        <span className="num font-bold text-ink">
                          ${p.current_price.toFixed(2)}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {p.is_split_scale_out && p.tp1_price && p.tp2_price ? (
                            <>
                              <span
                                className="rounded bg-amber-100/70 px-1.5 py-0.5 text-[10px] font-bold text-amber-800"
                                title="40% Profit Defensivo"
                              >
                                TP1 (40%) ${p.tp1_price.toFixed(2)}
                              </span>
                              <span
                                className="rounded bg-emerald-100/70 px-1.5 py-0.5 text-[10px] font-bold text-emerald-800"
                                title="60% Techo Realista"
                              >
                                TP2 (60%) ${p.tp2_price.toFixed(2)}
                              </span>
                            </>
                          ) : (
                            <span className="text-buy font-semibold">
                              TP Realista ${p.take_profit_price?.toFixed(2) ?? "—"}
                            </span>
                          )}
                        </div>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200 relative">
                        <div
                          className="h-full bg-gradient-to-r from-rose-400 via-amber-300 to-emerald-400 transition-all rounded-full"
                          style={{ width: `${progress}%` }}
                        />
                      </div>
                    </div>

                    {/* Insignia de Escudo Pérdida Cero ("Quedarse a 0") cuando ya se vendió el tramo defensivo */}
                    {p.net_zero_shield?.active && (
                      <div className="flex items-center justify-between rounded-md border border-emerald-200 bg-emerald-50/70 px-2.5 py-1.5 text-[10px] text-emerald-900">
                        <span className="font-bold flex items-center gap-1">
                          <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                          Escudo Pérdida Cero Activo: +${p.net_zero_shield.banked_realized_pnl_usd.toFixed(2)} ya cobrados ({p.net_zero_shield.banked_shares} acc)
                        </span>
                        <span className="num font-semibold">
                          Peor caso neto: ${p.net_zero_shield.worst_case_net_total_usd >= 0 ? "+" : ""}
                          ${p.net_zero_shield.worst_case_net_total_usd.toFixed(2)} · Objetivo neto: +$
                          {p.net_zero_shield.target_net_total_usd.toFixed(2)}
                        </span>
                      </div>
                    )}

                    {/* Alerta en vivo del Subagente #12 si detecta ajuste necesario */}
                    {diag && (
                      <div
                        className={clsx(
                          "mt-1 flex flex-col gap-1.5 rounded-md border p-2 text-[11px]",
                          diag.action_required
                            ? "border-amber-300 bg-amber-50/70 text-ink"
                            : "border-slate-200 bg-white text-ink-soft"
                        )}
                      >
                        <div className="flex items-center justify-between gap-1">
                          <span className="font-bold flex items-center gap-1 text-ink">
                            <Zap className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                            Subagente #12:{" "}
                            {diag.regime_code === "NET_ZERO_SHIELD_RUNNER_MODE"
                              ? `Escudo Pérdida Cero (${p.qty} acc protegidas)`
                              : diag.regime_code === "STRUCTURAL_BREAKDOWN_RELIEF_MODE"
                              ? "Corrección Brusca (Escalonar 40% / 60%)"
                              : diag.regime_code === "EXPANSION_ACCELERATION"
                              ? "Crecimiento Brusco a Favor"
                              : "Vigilancia Activa"}
                          </span>
                          <span className="num text-[10px] font-semibold text-ink-soft">
                            Pico MFE: ${diag.excursion_telemetry.peak_price_since_entry.toFixed(2)}{" "}
                            (+{diag.excursion_telemetry.mfe_r.toFixed(2)}R)
                          </span>
                        </div>

                        {diag.action_required && (
                          <>
                            <p className="text-[10px] text-ink-soft leading-snug">
                              {diag.proposal_explanation.action_summary}
                            </p>
                            <div className="flex items-center gap-1.5 pt-0.5">
                              <button
                                onClick={() => setConfirmingDiag(diag)}
                                className="flex-1 flex items-center justify-center gap-1 rounded bg-scan px-2.5 py-1.5 text-[11px] font-bold text-white shadow-xs hover:bg-blue-700 transition-colors"
                              >
                                <Wrench className="h-3 w-3" />
                                Aplicar Ajuste Dinámico en 1 Clic (Ver Motivo)
                              </button>
                              <button
                                onClick={() => {
                                  setTab("AUDIT");
                                  setAuditSubView("GUARDIAN");
                                }}
                                className="rounded border border-line bg-white px-2 py-1.5 text-[10px] font-semibold text-ink hover:bg-slate-50"
                              >
                                Detalles
                              </button>
                            </div>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center text-center text-xs text-ink-soft gap-1">
              <CheckCircle2 className="h-8 w-8 text-slate-300" />
              <p className="font-semibold text-ink">Sin posiciones abiertas</p>
              <p className="text-[11px]">
                Las órdenes Bracket ejecutadas aparecerán aquí con seguimiento en vivo de Stop Loss
                y Take Profit.
              </p>
            </div>
          ))}

        {tab === "HISTORY" &&
          (closedTrades.length > 0 ? (
            <div className="flex flex-col divide-y divide-line text-xs">
              {closedTrades.map((t) => {
                const isWin = t.realized_pnl_usd >= 0;

                return (
                  <div key={t.trade_id} className="flex items-center justify-between py-2">
                    <div className="flex flex-col">
                      <div className="flex items-center gap-1.5">
                        <span className="font-bold text-ink">{t.ticker}</span>
                        <span className="text-[10px] uppercase rounded bg-slate-100 px-1 text-ink-soft">
                          {t.execution_mode}
                        </span>
                      </div>
                      <span className="num text-[11px] text-ink-soft">
                        ${t.entry_price.toFixed(2)} → ${t.exit_price.toFixed(2)} · {t.exit_reason}
                      </span>
                    </div>

                    <div className="flex flex-col text-right">
                      <span
                        className={clsx("num font-bold", isWin ? "text-buy" : "text-sell")}
                      >
                        {isWin ? "+" : ""}${t.realized_pnl_usd.toFixed(2)} (
                        {t.realized_pnl_pct.toFixed(2)}%)
                      </span>
                      {t.duration_seconds && (
                        <span className="num text-[10px] text-ink-soft flex items-center justify-end gap-0.5">
                          <Clock className="h-2.5 w-2.5" />
                          {Math.floor(t.duration_seconds / 60)}m {t.duration_seconds % 60}s
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="flex h-full flex-col items-center justify-center text-center text-xs text-ink-soft gap-1">
              <Clock className="h-8 w-8 text-slate-300" />
              <p className="font-semibold text-ink">Sin operaciones cerradas en esta sesión</p>
              <p className="text-[11px]">
                El historial auditado con PnL neto se registrará aquí automáticamente.
              </p>
            </div>
          ))}

        {tab === "AUDIT" && (
          <div className="flex flex-col gap-2.5 text-xs">
            {/* Cabecera Dual de Subagentes #10 y #11 + Switch Auto-Adaptación */}
            <div className="flex flex-col gap-2 rounded-lg border border-line bg-slate-50/80 p-2.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Sparkles className="h-4 w-4 text-scan" />
                  <span className="font-bold text-ink">
                    Arquitectura Dual de Auditoría en Vivo
                  </span>
                </div>
                <button
                  onClick={() => {
                    liveIntelQ.refetch();
                    runAuditMutation.mutate(false);
                  }}
                  disabled={liveIntelQ.isFetching || runAuditMutation.isPending}
                  className="flex items-center gap-1 rounded bg-scan-bg px-2 py-1 text-[10px] font-bold text-scan hover:bg-blue-100 transition-colors disabled:opacity-50"
                >
                  <RefreshCw
                    className={clsx(
                      "h-3 w-3",
                      (liveIntelQ.isFetching || runAuditMutation.isPending) && "animate-spin"
                    )}
                  />
                  Refrescar
                </button>
              </div>

              {/* Interruptor de Auto-Adaptación en Vivo (Subagente #12) */}
              <div className="flex items-center justify-between rounded-md bg-white px-2.5 py-1.5 border border-line/80">
                <div className="flex flex-col">
                  <span className="text-[11px] font-bold text-ink flex items-center gap-1">
                    <Zap className="h-3 w-3 text-amber-500" />
                    Auto-Adaptación de Órdenes Activas (Subagente #12)
                  </span>
                  <span className="text-[10px] text-ink-soft">
                    Ajusta SL/TP automáticamente en Alpaca ante giros bruscos y guarda auditoría.
                  </span>
                </div>
                <button
                  onClick={() => toggleAutoAdaptMutation.mutate(!autoAdaptEnabled)}
                  disabled={toggleAutoAdaptMutation.isPending}
                  className={clsx(
                    "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 ease-in-out",
                    autoAdaptEnabled ? "bg-buy" : "bg-slate-300"
                  )}
                  title="Activar/Desactivar ajuste automático de órdenes activas en Alpaca"
                >
                  <span
                    className={clsx(
                      "pointer-events-none inline-block h-4 w-4 transform rounded-full bg-white shadow ring-0 transition duration-200 ease-in-out",
                      autoAdaptEnabled ? "translate-x-4" : "translate-x-0"
                    )}
                  />
                </button>
              </div>

              {/* Sub-navegación entre Subagente #12 (Posiciones/Mercado), Subagente #11 (Clústeres) y Registro Auditado */}
              <div className="grid grid-cols-3 gap-1 rounded-md bg-slate-200/70 p-0.5 text-[10px] font-bold">
                <button
                  onClick={() => setAuditSubView("GUARDIAN")}
                  className={clsx(
                    "flex items-center justify-center gap-1 rounded py-1 transition-colors",
                    auditSubView === "GUARDIAN"
                      ? "bg-white text-scan shadow-2xs"
                      : "text-ink-soft hover:text-ink"
                  )}
                >
                  <Activity className="h-3 w-3" />
                  Sub #12 · Posiciones ({sub12?.active_positions_count ?? 0})
                </button>
                <button
                  onClick={() => setAuditSubView("CLUSTERS")}
                  className={clsx(
                    "flex items-center justify-center gap-1 rounded py-1 transition-colors",
                    auditSubView === "CLUSTERS"
                      ? "bg-white text-scan shadow-2xs"
                      : "text-ink-soft hover:text-ink"
                  )}
                >
                  <Layers className="h-3 w-3" />
                  Sub #11 · 17 Clústeres ({sub11?.total_assets_audited ?? 248})
                </button>
                <button
                  onClick={() => setAuditSubView("LOG")}
                  className={clsx(
                    "flex items-center justify-center gap-1 rounded py-1 transition-colors",
                    auditSubView === "LOG"
                      ? "bg-white text-scan shadow-2xs"
                      : "text-ink-soft hover:text-ink"
                  )}
                >
                  <FileText className="h-3 w-3" />
                  Bitácora ({auditLogs.length})
                </button>
              </div>
            </div>

            {/* VISTA 1: SUBAGENTE #12 - GUARDIÁN DINÁMICO DE POSICIONES Y RÉGIMEN */}
            {auditSubView === "GUARDIAN" && (
              <div className="flex flex-col gap-2.5">
                {/* Pulso Macro y Sectorial en Tiempo Real */}
                {sub12?.global_market_pulse && (
                  <div className="flex flex-col gap-1.5 rounded-lg border border-line bg-white p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] uppercase font-bold text-ink-soft">
                        Pulso Macro / Sectorial en Tiempo Real
                      </span>
                      <span className="num text-[10px] text-ink-soft">
                        Latencia: {sub12.execution_latency_ms} ms
                      </span>
                    </div>
                    <p className="text-[11px] font-bold text-ink">
                      {sub12.global_market_pulse.headline}
                    </p>
                    <div className="grid grid-cols-4 gap-1.5 pt-1 text-center text-[10px]">
                      <div className="rounded bg-slate-50 p-1 border border-line/50">
                        <span className="text-ink-soft block">SOXX (5d)</span>
                        <span
                          className={clsx(
                            "num font-bold",
                            sub12.global_market_pulse.soxx_ret_5d_pct >= 0
                              ? "text-buy"
                              : "text-sell"
                          )}
                        >
                          {sub12.global_market_pulse.soxx_ret_5d_pct >= 0 ? "+" : ""}
                          {sub12.global_market_pulse.soxx_ret_5d_pct}%
                        </span>
                      </div>
                      <div className="rounded bg-slate-50 p-1 border border-line/50">
                        <span className="text-ink-soft block">QQQ (5d)</span>
                        <span
                          className={clsx(
                            "num font-bold",
                            sub12.global_market_pulse.qqq_ret_5d_pct >= 0
                              ? "text-buy"
                              : "text-sell"
                          )}
                        >
                          {sub12.global_market_pulse.qqq_ret_5d_pct >= 0 ? "+" : ""}
                          {sub12.global_market_pulse.qqq_ret_5d_pct}%
                        </span>
                      </div>
                      <div className="rounded bg-slate-50 p-1 border border-line/50">
                        <span className="text-ink-soft block">^VIX Miedo</span>
                        <span
                          className={clsx(
                            "num font-bold",
                            sub12.global_market_pulse.vix_level >= 19
                              ? "text-amber-600"
                              : "text-ink"
                          )}
                        >
                          {sub12.global_market_pulse.vix_level}
                        </span>
                      </div>
                      <div className="rounded bg-slate-50 p-1 border border-line/50">
                        <span className="text-ink-soft block">Bono 10Y</span>
                        <span className="num font-bold text-ink">
                          {sub12.global_market_pulse.tnx_10y_yield}%
                        </span>
                      </div>
                    </div>
                  </div>
                )}

                {/* Diagnóstico de cada Posición Activa (ej. NVDA) */}
                {sub12?.positions_diagnostics && sub12.positions_diagnostics.length > 0 ? (
                  sub12.positions_diagnostics.map((diag) => {
                    const isHighUrgency = diag.urgency === "HIGH";
                    return (
                      <div
                        key={diag.symbol}
                        className={clsx(
                          "flex flex-col gap-2 rounded-lg border p-3",
                          diag.action_required && isHighUrgency
                            ? "border-amber-300 bg-amber-50/50"
                            : "border-line bg-white"
                        )}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex flex-col">
                            <div className="flex items-center gap-1.5">
                              <span className="font-bold text-sm text-ink">{diag.symbol}</span>
                              <span className="rounded bg-slate-200/80 px-1.5 py-0.5 text-[10px] font-bold text-ink">
                                {diag.sector_etf} · {diag.cluster_id}
                              </span>
                              {diag.action_required && (
                                <span className="rounded bg-amber-500 px-1.5 py-0.5 text-[9px] font-bold text-white uppercase">
                                  Ajuste Recomendado
                                </span>
                              )}
                            </div>
                            <span className="text-[11px] font-bold text-ink mt-1">
                              {diag.headline}
                            </span>
                          </div>
                        </div>

                        {/* Trazabilidad MFE (Crecimiento Miércoles) vs Caída (Jueves/Viernes) */}
                        <div className="grid grid-cols-3 gap-1.5 rounded-md bg-white/90 p-2 border border-line/70 text-[10px]">
                          <div>
                            <span className="text-ink-soft block">Entrada ({diag.entry_date})</span>
                            <span className="num font-bold text-ink">
                              ${diag.entry_price.toFixed(2)} ({diag.qty} acc)
                            </span>
                          </div>
                          <div>
                            <span className="text-ink-soft block">
                              Pico MFE ({diag.excursion_telemetry.peak_date})
                            </span>
                            <span className="num font-bold text-buy">
                              ${diag.excursion_telemetry.peak_price_since_entry.toFixed(2)} (+
                              {diag.excursion_telemetry.mfe_r}R / +$
                              {diag.excursion_telemetry.mfe_total_usd.toFixed(2)})
                            </span>
                          </div>
                          <div>
                            <span className="text-ink-soft block">Peor Sesión</span>
                            <span className="num font-bold text-sell">
                              {diag.excursion_telemetry.worst_single_day_drop_pct}% (
                              {diag.excursion_telemetry.worst_single_day_date})
                            </span>
                          </div>
                        </div>

                        {/* Variables en Tiempo Real del Activo */}
                        <div className="grid grid-cols-4 gap-1 text-[10px] text-center">
                          <div className="rounded bg-white px-1.5 py-1 border border-line/50">
                            <span className="text-ink-soft block">EMA20 / SMA50</span>
                            <span className="num font-semibold text-ink">
                              ${diag.realtime_variables.ema_20} / ${diag.realtime_variables.sma_50}
                            </span>
                          </div>
                          <div className="rounded bg-white px-1.5 py-1 border border-line/50">
                            <span className="text-ink-soft block">VWAP 15m</span>
                            <span className="num font-semibold text-ink">
                              ${diag.realtime_variables.vwap_15m} (
                              {diag.realtime_variables.vwap_spread_pct >= 0 ? "+" : ""}
                              {diag.realtime_variables.vwap_spread_pct}%)
                            </span>
                          </div>
                          <div className="rounded bg-white px-1.5 py-1 border border-line/50">
                            <span className="text-ink-soft block">Flujo DMI</span>
                            <span className="num font-semibold text-sell">
                              +DI {diag.realtime_variables.plus_di} / -DI{" "}
                              {diag.realtime_variables.minus_di}
                            </span>
                          </div>
                          <div className="rounded bg-white px-1.5 py-1 border border-line/50">
                            <span className="text-ink-soft block">Stoch %K / %D</span>
                            <span className="num font-semibold text-scan">
                              {diag.realtime_variables.stoch_k} / {diag.realtime_variables.stoch_d}
                            </span>
                          </div>
                        </div>

                        {/* Comparativa de Niveles: Foto Fija Actual vs Adaptación Propuesta */}
                        <div className="grid grid-cols-2 gap-2 rounded-md bg-white p-2 border border-line text-[11px]">
                          <div className="flex flex-col border-r border-line pr-2">
                            <span className="text-[10px] font-bold uppercase text-ink-soft">
                              Foto Fija Actual (Alpaca)
                            </span>
                            <div className="flex justify-between mt-1">
                              <span className="text-ink-soft">Stop Loss:</span>
                              <span className="num font-bold text-sell">
                                ${diag.current_levels.stop_loss_price?.toFixed(2) ?? "—"} (-$
                                {diag.current_levels.max_loss_usd.toFixed(2)})
                              </span>
                            </div>
                            <div className="flex justify-between">
                              <span className="text-ink-soft">Take Profit:</span>
                              <span className="num font-bold text-ink">
                                ${diag.current_levels.take_profit_price?.toFixed(2) ?? "—"} (+$
                                {diag.current_levels.target_profit_usd.toFixed(2)})
                              </span>
                            </div>
                          </div>

                          <div className="flex flex-col pl-1">
                            <span className="text-[10px] font-bold uppercase text-scan">
                              Propuesta Adaptada Sub #11
                            </span>
                            <div className="flex justify-between mt-1">
                              <span className="text-ink-soft">Nuevo SL:</span>
                              <span className="num font-bold text-buy">
                                ${diag.recommended_levels.stop_loss_price?.toFixed(2) ?? "—"} (Ahorra
                                +${diag.recommended_levels.risk_reduction_usd.toFixed(2)})
                              </span>
                            </div>
                            <div className="flex justify-between">
                              <span className="text-ink-soft">Nuevo TP:</span>
                              <span className="num font-bold text-scan">
                                ${diag.recommended_levels.take_profit_price?.toFixed(2) ?? "—"} (+$
                                {diag.recommended_levels.target_profit_usd.toFixed(2)})
                              </span>
                            </div>
                          </div>
                        </div>

                        {diag.action_required ? (
                          <button
                            onClick={() => setConfirmingDiag(diag)}
                            className="flex items-center justify-center gap-1.5 rounded-lg bg-scan py-2 px-3 text-xs font-bold text-white shadow-xs hover:bg-blue-700 transition-colors"
                          >
                            <Wrench className="h-3.5 w-3.5" />
                            Aplicar Ajuste Dinámico en 1 Clic (Revisar Explicación)
                          </button>
                        ) : (
                          <div className="flex items-center justify-center gap-1 rounded bg-emerald-50 py-1.5 text-[11px] font-semibold text-buy">
                            <Check className="h-3.5 w-3.5" /> Niveles OCO sincronizados con la
                            realidad actual del mercado
                          </div>
                        )}
                      </div>
                    );
                  })
                ) : (
                  <div className="flex h-32 flex-col items-center justify-center rounded-lg border border-line bg-slate-50 p-4 text-center">
                    <ShieldCheck className="h-7 w-7 text-slate-400 mb-1" />
                    <p className="font-bold text-ink">Sin posiciones abiertas que adaptar</p>
                    <p className="text-[10px] text-ink-soft">
                      En cuanto se abra una posición en Alpaca, el Subagente #12 vigilará su
                      evolución, sector y volatilidad cada 8s.
                    </p>
                  </div>
                )}
              </div>
            )}

            {/* VISTA 2: SUBAGENTE #11 - AUDITORÍA DE LOS 17 CLÚSTERES Y CÁLCULOS */}
            {auditSubView === "CLUSTERS" && sub11 && (
              <div className="flex flex-col gap-2.5">
                {/* Sello de Integridad Matemática */}
                <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50/60 p-2.5">
                  <div className="flex items-center gap-2">
                    <Cpu className="h-4 w-4 text-buy shrink-0" />
                    <div className="flex flex-col">
                      <span className="font-bold text-ink text-[11px]">
                        Integridad Matemática de los 17 Subagentes:{" "}
                        {sub11.math_integrity.integrity_score_pct}%
                      </span>
                      <span className="text-[10px] text-ink-soft">
                        {sub11.math_integrity.valid_snapshots}/{sub11.total_assets_audited} activos
                        verificados · {sub11.math_integrity.anomalies_detected} anomalías · Latencia{" "}
                        {sub11.execution_latency_ms} ms
                      </span>
                    </div>
                  </div>
                  <span className="rounded bg-buy px-1.5 py-0.5 text-[9px] font-bold text-white">
                    VERIFICADO
                  </span>
                </div>

                {/* Radar de Pre-Activación (Near-Triggers %K <= 34) */}
                <div className="flex flex-col gap-1.5 rounded-lg border border-line bg-white p-2.5">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-ink text-[11px] flex items-center gap-1">
                      <Radar className="h-3.5 w-3.5 text-scan" />
                      Radar de Pre-Activación ({sub11.near_triggers_radar.length} activos en zona baja)
                    </span>
                  </div>
                  <div className="flex flex-col divide-y divide-line max-h-40 overflow-y-auto">
                    {sub11.near_triggers_radar.slice(0, 6).map((nt) => (
                      <div key={nt.ticker} className="py-1.5 flex flex-col gap-0.5">
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-1.5">
                            <span className="font-bold text-ink">{nt.ticker}</span>
                            <span className="text-[9px] rounded bg-slate-100 px-1 text-ink-soft">
                              {nt.cluster_id}
                            </span>
                          </div>
                          <span className="num text-[10px] font-bold text-scan">
                            Score {nt.quant_score} · %K {nt.stoch_k} / %D {nt.stoch_d}
                          </span>
                        </div>
                        <p className="text-[10px] text-ink-soft leading-tight">{nt.audit_note}</p>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Matriz de los 17 Clústeres */}
                <div className="grid grid-cols-2 gap-1.5">
                  {sub11.cluster_health_matrix.map((cl) => (
                    <div
                      key={cl.cluster_id}
                      className="flex flex-col gap-1 rounded-lg border border-line bg-slate-50/70 p-2 text-[10px]"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-ink truncate">{cl.cluster_id}</span>
                        <span className="rounded bg-white px-1 py-0.2 border border-line font-semibold text-ink-soft">
                          {cl.benchmark_etf}
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-ink-soft">
                        <span>Alcistas: {cl.advancing_pct}%</span>
                        <span className="num font-semibold text-ink">
                          Score Med: {cl.avg_quant_score}
                        </span>
                      </div>
                      <div className="flex items-center justify-between text-[9px]">
                        <span className="text-ink-soft">
                          Sobreventa: <b>{cl.oversold_Zone_count}</b>
                        </span>
                        <span className="font-bold text-scan">
                          Top: {cl.top_ticker} ({cl.top_ticker_score})
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* VISTA 3: BITÁCORA AUDITADA DE AJUSTES DINÁMICOS (AUTOMÁTICOS Y 1-CLIC) */}
            {auditSubView === "LOG" && (
              <div className="flex flex-col gap-2">
                {auditLogs.length > 0 ? (
                  auditLogs.map((rec) => {
                    const isAuto = rec.trigger_mode.includes("AUTO");
                    const isExpanded = expandedLogId === rec.adjustment_id;
                    return (
                      <div
                        key={rec.adjustment_id}
                        className="flex flex-col gap-1.5 rounded-lg border border-line bg-white p-2.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-1.5">
                            <span className="font-bold text-ink">{rec.symbol}</span>
                            <span
                              className={clsx(
                                "rounded px-1.5 py-0.2 text-[9px] font-bold uppercase",
                                isAuto
                                  ? "bg-purple-100 text-purple-800"
                                  : "bg-blue-100 text-scan"
                              )}
                            >
                              {isAuto ? "AUTO SUBAGENTE #12" : "MANUAL 1-CLIC"}
                            </span>
                          </div>
                          <span className="num text-[10px] text-ink-soft">
                            {new Date(rec.timestamp).toLocaleString("es-ES", {
                              day: "2-digit",
                              month: "2-digit",
                              hour: "2-digit",
                              minute: "2-digit",
                            })}
                          </span>
                        </div>

                        <p className="font-semibold text-ink text-[11px] leading-snug">
                          {rec.headline}
                        </p>

                        <div className="flex items-center justify-between rounded bg-slate-50 px-2 py-1 text-[10px] num border border-line/60">
                          <span>
                            SL: <b>${rec.previous_levels.stop_loss_price ?? "—"}</b> →{" "}
                            <b className="text-buy">${rec.new_levels.stop_loss_price ?? "—"}</b>
                          </span>
                          <span>
                            TP: <b>${rec.previous_levels.take_profit_price ?? "—"}</b> →{" "}
                            <b className="text-scan">${rec.new_levels.take_profit_price ?? "—"}</b>
                          </span>
                        </div>

                        <button
                          onClick={() =>
                            setExpandedLogId(isExpanded ? null : rec.adjustment_id)
                          }
                          className="text-left text-[10px] font-semibold text-scan hover:underline"
                        >
                          {isExpanded
                            ? "▲ Ocultar motivo de auditoría"
                            : "▼ Ver explicación y evidencia guardada"}
                        </button>

                        {isExpanded && (
                          <div className="mt-1 flex flex-col gap-1.5 rounded bg-slate-50 p-2 text-[10px] text-ink-soft border border-line/50">
                            <p className="leading-relaxed text-ink">{rec.why_proposed}</p>
                            {rec.quantitative_evidence?.length > 0 && (
                              <ul className="list-disc pl-4 space-y-0.5">
                                {rec.quantitative_evidence.map((ev, i) => (
                                  <li key={i}>{ev}</li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                ) : (
                  <div className="flex h-36 flex-col items-center justify-center text-center text-xs text-ink-soft gap-1">
                    <FileText className="h-7 w-7 text-slate-300" />
                    <p className="font-semibold text-ink">Sin ajustes registrados todavía</p>
                    <p className="text-[10px]">
                      Cada ajuste ejecutado en modo &quot;1 Clic&quot; o en &quot;Auto-Adaptación&quot;
                      quedará registrado aquí con su justificación cuantitativa completa.
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {tab === "ANALYTICS" && (
          <div className="flex flex-col gap-3 text-xs">
            {/* 1. Tear Sheet en Vivo + Exportación CSV */}
            <div className="rounded-lg border border-line bg-slate-50/50 p-3 flex flex-col gap-2.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5 font-bold text-ink">
                  <BarChart3 className="h-4 w-4 text-scan" />
                  <span>Tear Sheet en Vivo</span>
                </div>
                <button
                  type="button"
                  onClick={handleExportCsv}
                  disabled={!closedTrades.length}
                  className="flex items-center gap-1 rounded border border-line bg-white px-2 py-1 text-[10px] font-bold text-ink hover:border-scan hover:text-scan disabled:opacity-40 cursor-pointer"
                  title="Descargar historial de operaciones cerradas en CSV"
                >
                  <Download className="h-3 w-3" /> Exportar CSV
                </button>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div className="rounded-md border border-line bg-white p-2">
                  <div className="text-[10px] text-ink-soft font-semibold">PnL Neto Realizado</div>
                  <div
                    className={clsx(
                      "num text-sm font-bold mt-0.5",
                      (summary?.performance?.net_realized_pnl_usd ?? 0) >= 0 ? "text-buy" : "text-sell",
                    )}
                  >
                    {(summary?.performance?.net_realized_pnl_usd ?? 0) >= 0 ? "+" : ""}$
                    {(summary?.performance?.net_realized_pnl_usd ?? 0).toFixed(2)}
                  </div>
                </div>
                <div className="rounded-md border border-line bg-white p-2">
                  <div className="text-[10px] text-ink-soft font-semibold">Win Rate / Trades</div>
                  <div className="num text-sm font-bold text-ink mt-0.5">
                    {summary?.performance?.win_rate_pct != null ? `${summary.performance.win_rate_pct}%` : "—"}{" "}
                    <span className="text-[10px] font-normal text-ink-soft">
                      ({summary?.performance?.total_closed_trades ?? 0} cerr.)
                    </span>
                  </div>
                </div>
                <div className="rounded-md border border-line bg-white p-2">
                  <div className="text-[10px] text-ink-soft font-semibold">Profit Factor</div>
                  <div className="num text-sm font-bold text-ink mt-0.5">
                    {summary?.performance?.profit_factor != null ? summary.performance.profit_factor : "—"}
                  </div>
                </div>
                <div className="rounded-md border border-line bg-white p-2">
                  <div className="text-[10px] text-ink-soft font-semibold">Expectancy (R Medio)</div>
                  <div
                    className={clsx(
                      "num text-sm font-bold mt-0.5",
                      (summary?.performance?.avg_rr_ratio ?? 0) >= 0 ? "text-buy" : "text-sell",
                    )}
                  >
                    {summary?.performance?.avg_rr_ratio != null
                      ? `${summary.performance.avg_rr_ratio >= 0 ? "+" : ""}${summary.performance.avg_rr_ratio}R`
                      : "—"}
                  </div>
                </div>
              </div>
            </div>

            {/* 2. Explorador de Backtest 3 Años (Full Auto) */}
            <div className="rounded-lg border border-line bg-slate-50/50 p-3 flex flex-col gap-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-bold text-ink">
                  <Activity className="h-4 w-4 text-emerald-600" />
                  <span>Backtest Cuantitativo 3A</span>
                </div>
                <button
                  type="button"
                  onClick={() => runBacktestMutation.mutate()}
                  disabled={runBacktestMutation.isPending}
                  className="flex items-center gap-1 rounded bg-scan px-2.5 py-1 text-[10px] font-bold text-white hover:bg-blue-700 disabled:opacity-50 cursor-pointer"
                >
                  {runBacktestMutation.isPending ? (
                    <RefreshCw className="h-3 w-3 animate-spin" />
                  ) : (
                    <Play className="h-3 w-3" />
                  )}
                  {runBacktestMutation.isPending ? "Simulando..." : "Ejecutar Backtest"}
                </button>
              </div>

              {backtestQ.isLoading ? (
                <div className="py-4 text-center text-[11px] text-ink-soft">Cargando informe de backtest...</div>
              ) : backtestQ.data?.summary ? (
                <>
                  <div className="grid grid-cols-3 gap-1.5 text-center">
                    <div className="rounded border border-line bg-white p-1.5">
                      <div className="text-[9.5px] text-ink-soft font-semibold">Retorno 3A</div>
                      <div
                        className={clsx(
                          "num text-xs font-bold",
                          backtestQ.data.summary.total_return_pct >= 0 ? "text-buy" : "text-sell",
                        )}
                      >
                        {backtestQ.data.summary.total_return_pct >= 0 ? "+" : ""}
                        {backtestQ.data.summary.total_return_pct}%
                      </div>
                    </div>
                    <div className="rounded border border-line bg-white p-1.5">
                      <div className="text-[9.5px] text-ink-soft font-semibold">Max DD</div>
                      <div className="num text-xs font-bold text-sell">
                        -{backtestQ.data.summary.max_drawdown_pct}%
                      </div>
                    </div>
                    <div className="rounded border border-line bg-white p-1.5">
                      <div className="text-[9.5px] text-ink-soft font-semibold">Win Rate</div>
                      <div className="num text-xs font-bold text-ink">
                        {backtestQ.data.summary.win_rate_pct}% ({backtestQ.data.summary.total_closed_trades})
                      </div>
                    </div>
                  </div>

                  {backtestQ.data.exit_reasons && Object.keys(backtestQ.data.exit_reasons).length > 0 && (
                    <div className="rounded border border-line bg-white p-2">
                      <div className="text-[10px] font-bold uppercase text-ink-soft mb-1">Motivos de Salida</div>
                      <div className="flex flex-wrap gap-1.5">
                        {Object.entries(backtestQ.data.exit_reasons).map(([reason, count]) => (
                          <span
                            key={reason}
                            className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-ink"
                          >
                            {reason}: {count}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {backtestQ.data.cluster_breakdown && Object.keys(backtestQ.data.cluster_breakdown).length > 0 && (
                    <div className="rounded border border-line bg-white p-2">
                      <div className="text-[10px] font-bold uppercase text-ink-soft mb-1.5">
                        Rendimiento por Clúster
                      </div>
                      <div className="flex flex-col gap-1 max-h-40 overflow-y-auto">
                        {Object.entries(backtestQ.data.cluster_breakdown)
                          .sort((a, b) => b[1].pnl - a[1].pnl)
                          .map(([cid, st]) => (
                            <div
                              key={cid}
                              className="flex items-center justify-between text-[10.5px] border-b border-line/40 pb-1 last:border-0"
                            >
                              <span className="font-semibold text-ink truncate pr-2">{cid}</span>
                              <span className="num shrink-0 font-bold">
                                <span className="text-ink-soft font-normal mr-1.5">
                                  {st.wins}/{st.trades} ({st.win_rate_pct}%)
                                </span>
                                <span className={st.pnl >= 0 ? "text-buy" : "text-sell"}>
                                  {st.pnl >= 0 ? "+" : ""}${st.pnl.toFixed(2)}
                                </span>
                              </span>
                            </div>
                          ))}
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="py-4 text-center text-[11px] text-ink-soft">
                  Sin informe de backtest todavía. Pulsa &ldquo;Ejecutar Backtest&rdquo; para lanzar la simulación de 3 años.
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* MODAL / SOLICITUD DE CONFIRMACIÓN CON EXPLICACIÓN DETALLADA (1-CLIC) */}
      {confirmingDiag && (
        <div className="absolute inset-0 z-30 flex flex-col bg-slate-900/60 backdrop-blur-xs p-3 overflow-y-auto">
          <div className="my-auto flex flex-col gap-3 rounded-xl border border-line bg-white p-3.5 shadow-xl text-xs">
            <div className="flex items-start justify-between border-b border-line pb-2">
              <div className="flex items-center gap-1.5">
                <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0" />
                <span className="font-bold text-ink text-sm">
                  Solicitud de Ajuste Dinámico · {confirmingDiag.symbol}
                </span>
              </div>
              <button
                onClick={() => setConfirmingDiag(null)}
                className="rounded p-0.5 text-ink-soft hover:bg-slate-100 hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Motivo Detallado de por qué se propone el ajuste */}
            <div className="flex flex-col gap-1.5 rounded-lg bg-amber-50/70 border border-amber-200 p-2.5">
              <span className="text-[10px] font-bold uppercase text-amber-900">
                ¿Por qué propone el Subagente #12 este ajuste?
              </span>
              <p className="text-[11px] text-ink leading-relaxed">
                {confirmingDiag.proposal_explanation.why_proposed}
              </p>
            </div>

            {/* Evidencia Cuantitativa en Tiempo Real */}
            <div className="flex flex-col gap-1 rounded-lg bg-slate-50 border border-line p-2.5">
              <span className="text-[10px] font-bold uppercase text-ink-soft">
                Evidencia Cuantitativa Verificada
              </span>
              <ul className="list-disc pl-4 space-y-1 text-[10px] text-ink">
                {confirmingDiag.proposal_explanation.quantitative_evidence.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </div>

            {/* Resumen de Cambio en las Órdenes OCO de Alpaca */}
            <div className="grid grid-cols-2 gap-2 rounded-lg border border-line p-2 text-[11px]">
              <div className="flex flex-col">
                <span className="text-[10px] text-ink-soft font-semibold">Stop Loss (Orden Stop)</span>
                <div className="flex items-center gap-1 num font-bold mt-0.5">
                  <span className="text-sell">
                    ${confirmingDiag.current_levels.stop_loss_price?.toFixed(2)}
                  </span>
                  <ArrowRight className="h-3 w-3 text-ink-soft" />
                  <span className="text-buy">
                    ${confirmingDiag.recommended_levels.stop_loss_price?.toFixed(2)}
                  </span>
                </div>
                <span className="text-[10px] text-buy font-semibold">
                  Ahorra +${confirmingDiag.recommended_levels.risk_reduction_usd.toFixed(2)} de
                  riesgo
                </span>
              </div>

              <div className="flex flex-col border-l border-line pl-2">
                <span className="text-[10px] text-ink-soft font-semibold">
                  Take Profit (Orden Limit)
                </span>
                <div className="flex items-center gap-1 num font-bold mt-0.5">
                  <span className="text-ink-soft">
                    ${confirmingDiag.current_levels.take_profit_price?.toFixed(2)}
                  </span>
                  <ArrowRight className="h-3 w-3 text-ink-soft" />
                  <span className="text-scan">
                    ${confirmingDiag.recommended_levels.take_profit_price?.toFixed(2)}
                  </span>
                </div>
                <span className="text-[10px] text-ink-soft">
                  Objetivo realista (+${confirmingDiag.recommended_levels.target_profit_usd.toFixed(2)})
                </span>
              </div>
            </div>

            <p className="text-[10px] text-ink-soft leading-tight">
              {confirmingDiag.proposal_explanation.decision_helper_note}
            </p>

            <div className="flex items-center gap-2 pt-1">
              <button
                onClick={() => setConfirmingDiag(null)}
                className="flex-1 rounded-lg border border-line bg-white py-2 text-xs font-semibold text-ink hover:bg-slate-50"
              >
                Cancelar
              </button>
              <button
                onClick={() => applyDynamicAdjMutation.mutate(confirmingDiag)}
                disabled={applyDynamicAdjMutation.isPending}
                className="flex-2 flex items-center justify-center gap-1.5 rounded-lg bg-scan py-2 px-3 text-xs font-bold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                {applyDynamicAdjMutation.isPending
                  ? "Actualizando en Alpaca..."
                  : "Confirmar y Ejecutar Ajuste en Alpaca"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Footer Fijo de Métricas Profesionales + Sparkline */}
      <div className="border-t border-line bg-slate-50/70 p-3 flex flex-col gap-2">
        <div className="grid grid-cols-3 gap-2 text-center text-xs">
          <div className="flex flex-col rounded bg-white p-1.5 border border-line/60">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Win Rate</span>
            <span className="num font-bold text-ink">
              {summary?.performance?.win_rate_pct != null
                ? `${summary.performance.win_rate_pct}%`
                : "—"}
            </span>
          </div>
          <div className="flex flex-col rounded bg-white p-1.5 border border-line/60">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Profit Factor</span>
            <span className="num font-bold text-ink">
              {summary?.performance?.profit_factor != null
                ? summary.performance.profit_factor
                : "—"}
            </span>
          </div>
          <div className="flex flex-col rounded bg-white p-1.5 border border-line/60">
            <span className="text-[10px] uppercase font-bold text-ink-soft">Ratio R:R Medio</span>
            <span className="num font-bold text-buy">
              {summary?.performance?.avg_rr_ratio != null
                ? `1:${summary.performance.avg_rr_ratio}`
                : "1:2.0"}
            </span>
          </div>
        </div>

        {/* Sparkline de Curva de Equidad */}
        <div className="flex items-center justify-between text-[10px] text-ink-soft px-1">
          <span>Curva de Equidad</span>
          <span className="num font-semibold text-ink">
            ${summary?.effective_portfolio_value?.toFixed(2) ?? "5,000.00"}
          </span>
        </div>
        <div className="h-7 w-full overflow-hidden rounded bg-white border border-line/40 px-1 py-0.5">
          {equityPoints.length > 1 ? (
            <svg
              className="h-full w-full overflow-visible"
              preserveAspectRatio="none"
              viewBox="0 0 100 30"
            >
              <polyline
                fill="none"
                stroke="#059669"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                points={sparklineCoords}
              />
            </svg>
          ) : (
            <div className="flex h-full items-center justify-center text-[10px] text-slate-400">
              Base $5,000.00 · Se trazará tras cerrar operaciones
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
