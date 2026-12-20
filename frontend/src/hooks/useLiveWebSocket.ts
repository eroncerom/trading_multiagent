"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { API_BASE } from "@/lib/api";

export type DeskToastKind = "opportunity" | "order" | "fill" | "breaker" | "macro" | "audit";

export interface DeskToastItem {
  id: string;
  kind: DeskToastKind;
  title: string;
  detail: string;
  ticker?: string;
  createdAt: number;
}

function playDeskChime(kind: DeskToastKind) {
  if (typeof window === "undefined") return;
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    const notes =
      kind === "breaker"
        ? [520, 390, 310]
        : kind === "fill"
          ? [523.25, 659.25, 987.77]
          : kind === "order"
            ? [587.33, 880]
            : [659.25, 783.99];

    notes.forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = kind === "breaker" ? "triangle" : "sine";
      osc.frequency.setValueAtTime(freq, now + idx * 0.11);
      gain.gain.setValueAtTime(0.0001, now + idx * 0.11);
      gain.gain.exponentialRampToValueAtTime(0.06, now + idx * 0.11 + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.11 + 0.22);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * 0.11);
      osc.stop(now + idx * 0.11 + 0.24);
    });
    setTimeout(() => {
      ctx.close().catch(() => {});
    }, 800);
  } catch {
    // Autoplay bloqueado hasta primera interacción del usuario
  }
}

export function useLiveWebSocket() {
  const qc = useQueryClient();
  const [wsConnected, setWsConnected] = useState(false);
  const [alpacaStreamConnected, setAlpacaStreamConnected] = useState(false);
  const [toasts, setToasts] = useState<DeskToastItem[]>([]);
  const [soundEnabled, setSoundEnabled] = useState<boolean>(() => {
    if (typeof window === "undefined") return true;
    const saved = window.localStorage.getItem("quant_desk_sound");
    return saved !== "false";
  });
  const soundRef = useRef(soundEnabled);
  soundRef.current = soundEnabled;

  const toggleSound = useCallback(() => {
    setSoundEnabled((prev) => {
      const next = !prev;
      if (typeof window !== "undefined") {
        window.localStorage.setItem("quant_desk_sound", String(next));
      }
      return next;
    });
  }, []);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback((item: Omit<DeskToastItem, "id" | "createdAt">) => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    const toast: DeskToastItem = { ...item, id, createdAt: Date.now() };
    setToasts((prev) => [toast, ...prev].slice(0, 5));
    if (soundRef.current) {
      playDeskChime(item.kind);
    }
    const ttlMs = item.kind === "breaker" ? 14000 : 7500;
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, ttlMs);
  }, []);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let closedByCleanup = false;
    let attempt = 0;

    const wsUrl = `${API_BASE.replace(/^http/i, "ws").replace(/\/$/, "")}/ws/live`;

    const connect = () => {
      if (closedByCleanup) return;
      try {
        ws = new WebSocket(wsUrl);
      } catch {
        scheduleReconnect();
        return;
      }

      ws.onopen = () => {
        attempt = 0;
        setWsConnected(true);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg?.type !== "STATE_SNAPSHOT") return;

          if (msg.status) {
            qc.setQueryData(["scanner-status"], msg.status);
          }
          if (msg.alpaca_stream) {
            setAlpacaStreamConnected(Boolean(msg.alpaca_stream.connected));
          }
          if (Array.isArray(msg.opportunities)) {
            qc.setQueryData(["opportunities"], (prev: Record<string, unknown> | undefined) => {
              const nextWatch = Array.isArray(msg.market_watch)
                ? msg.market_watch
                : Array.isArray(prev?.market_watch)
                  ? prev.market_watch
                  : [];
              return {
                ...(prev || {}),
                count: msg.opportunities.length,
                scanner_running: Boolean(msg.status?.running),
                execution_mode: msg.status?.execution_mode ?? "MANUAL",
                last_scan_completed_at: msg.status?.last_scan_completed_at ?? null,
                opportunities: msg.opportunities,
                market_watch: nextWatch,
              };
            });
          }

          const events = Array.isArray(msg.events) ? msg.events : [];
          for (const ev of events) {
            if (ev.type === "OPPORTUNITY_ALERT") {
              const opp = ev.opportunity || {};
              pushToast({
                kind: "opportunity",
                ticker: ev.ticker,
                title: `⚡ Señal detectada: ${ev.ticker}`,
                detail: `Entrada $${Number(opp.entry_price || 0).toFixed(2)} · Score ${opp.quant_score ?? 0}/100 · SL $${Number(opp.stop_loss_price || 0).toFixed(2)}`,
              });
            } else if (ev.type === "ORDER_EXECUTED") {
              const ex = ev.execution || {};
              const sym = ex.broker_order_structure?.symbol || "";
              pushToast({
                kind: "order",
                ticker: sym || undefined,
                title: `✅ Orden Bracket enviada${sym ? `: ${sym}` : ""}`,
                detail: ex.message || `Estado: ${ex.status || "ENVIADA"}`,
              });
              qc.invalidateQueries({ queryKey: ["live-summary"] });
              qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
            } else if (ev.type === "ALPACA_TRADE_UPDATE") {
              const tu = ev.trade_update || {};
              const evName = String(tu.event || "").toLowerCase();
              const sym = String(tu.symbol || "").toUpperCase();
              const side = String(tu.side || "").toUpperCase();
              const sideLabel = side === "BUY" ? "COMPRA" : side === "SELL" ? "VENTA" : side;
              const qtyText = tu.qty != null ? ` ${Number(tu.qty)} acc.` : "";
              const priceText = tu.price != null ? ` @ $${Number(tu.price).toFixed(2)}` : "";
              const typeText = tu.order_type ? ` (${String(tu.order_type).toUpperCase()})` : "";

              if (evName === "fill") {
                pushToast({
                  kind: "fill",
                  ticker: sym || undefined,
                  title: side === "SELL"
                    ? `🎯 Salida ejecutada en Alpaca${sym ? `: ${sym}` : ""}`
                    : `🟢 Fill confirmado en Alpaca${sym ? `: ${sym}` : ""}`,
                  detail: `${sideLabel}${qtyText}${priceText}${typeText}`,
                });
              } else if (evName === "partial_fill") {
                const totalText = tu.order_qty != null ? `/${Number(tu.order_qty)}` : "";
                pushToast({
                  kind: "order",
                  ticker: sym || undefined,
                  title: `🌓 Fill parcial en Alpaca${sym ? `: ${sym}` : ""}`,
                  detail: `${sideLabel} ${tu.qty ?? ""}${totalText} acc.${priceText}`,
                });
              } else if (evName === "rejected" || evName === "expired") {
                pushToast({
                  kind: "macro",
                  ticker: sym || undefined,
                  title: evName === "rejected"
                    ? `⚠️ Orden rechazada por Alpaca${sym ? `: ${sym}` : ""}`
                    : `⏱️ Orden expirada en Alpaca${sym ? `: ${sym}` : ""}`,
                  detail: `${sideLabel}${tu.order_qty != null ? ` ${Number(tu.order_qty)} acc.` : ""} · Estado: ${String(tu.status || evName).toUpperCase()}`,
                });
              }

              if (
                ["fill", "partial_fill", "new", "accepted", "replaced", "canceled", "expired", "rejected"].includes(
                  evName,
                )
              ) {
                qc.invalidateQueries({ queryKey: ["live-summary"] });
                qc.invalidateQueries({ queryKey: ["live-audit-intelligence"] });
              }
            } else if (ev.type === "CIRCUIT_BREAKER_HALT") {
              pushToast({
                kind: "breaker",
                title: "🛑 CORTAFUEGOS 4% ACTIVADO",
                detail: String(ev.reason || "Motor detenido automáticamente para proteger el capital."),
              });
              qc.invalidateQueries({ queryKey: ["live-summary"] });
              qc.invalidateQueries({ queryKey: ["audit-reports"] });
            } else if (ev.type === "MACRO_REGIME_UPDATE") {
              const mr = ev.macro_regime || {};
              pushToast({
                kind: "macro",
                title: `🌐 Cambio de Régimen Macro: ${mr.status || "ACTUALIZADO"}`,
                detail: String(mr.reason || "Actualización de SPY / QQQ / Amplitud."),
              });
            } else if (ev.type === "SESSION_AUDIT_READY") {
              pushToast({
                kind: "audit",
                title: "📋 Auditoría de sesión lista",
                detail: `Informe ${ev.audit_id} disponible en el panel Auditor Crítico.`,
              });
              qc.invalidateQueries({ queryKey: ["audit-reports"] });
            }
          }
        } catch {
          // Ignorar paquetes JSON malformados
        }
      };

      ws.onerror = () => {
        ws?.close();
      };

      ws.onclose = () => {
        setWsConnected(false);
        setAlpacaStreamConnected(false);
        if (!closedByCleanup) {
          scheduleReconnect();
        }
      };
    };

    const scheduleReconnect = () => {
      attempt += 1;
      const delay = Math.min(15000, 1500 * Math.pow(1.6, Math.min(attempt, 5)));
      reconnectTimer = setTimeout(connect, delay);
    };

    connect();

    return () => {
      closedByCleanup = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close();
      }
    };
  }, [qc, pushToast]);

  return { wsConnected, alpacaStreamConnected, toasts, dismissToast, soundEnabled, toggleSound };
}
