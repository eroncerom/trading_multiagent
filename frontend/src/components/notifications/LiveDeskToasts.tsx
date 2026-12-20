"use client";

import React from "react";
import clsx from "clsx";
import { AlertOctagon, BadgeCheck, CheckCircle2, FileText, Globe, X, Zap } from "lucide-react";
import type { DeskToastItem } from "@/hooks/useLiveWebSocket";

interface LiveDeskToastsProps {
  toasts: DeskToastItem[];
  onDismiss: (id: string) => void;
  onSelectTicker?: (ticker: string) => void;
}

export function LiveDeskToasts({ toasts, onDismiss, onSelectTicker }: LiveDeskToastsProps) {
  if (!toasts.length) return null;

  return (
    <div className="fixed top-[96px] right-4 z-40 flex w-[340px] flex-col gap-2 pointer-events-none">
      {toasts.map((t) => {
        const Icon =
          t.kind === "breaker"
            ? AlertOctagon
            : t.kind === "fill"
              ? BadgeCheck
              : t.kind === "order"
                ? CheckCircle2
                : t.kind === "macro"
                  ? Globe
                  : t.kind === "audit"
                    ? FileText
                    : Zap;

        return (
          <div
            key={t.id}
            onClick={() => {
              if (t.ticker && onSelectTicker) {
                onSelectTicker(t.ticker);
                onDismiss(t.id);
              }
            }}
            className={clsx(
              "pointer-events-auto flex items-start gap-2.5 rounded-xl border p-3 shadow-lg backdrop-blur-md transition-all",
              t.ticker && onSelectTicker && "cursor-pointer hover:scale-[1.01]",
              t.kind === "breaker" && "border-rose-300 bg-rose-50/95 text-rose-950 dark:border-rose-800 dark:bg-rose-950/95 dark:text-rose-100",
              t.kind === "fill" && "border-emerald-400 bg-emerald-50/95 text-emerald-950 dark:border-emerald-700 dark:bg-emerald-950/95 dark:text-emerald-100",
              t.kind === "order" && "border-emerald-300 bg-emerald-50/95 text-emerald-950 dark:border-emerald-800 dark:bg-emerald-950/90 dark:text-emerald-100",
              t.kind === "opportunity" && "border-blue-300 bg-white/95 text-slate-900 dark:border-blue-800 dark:bg-slate-900/95 dark:text-slate-100",
              t.kind === "macro" && "border-amber-300 bg-amber-50/95 text-amber-950 dark:border-amber-800 dark:bg-amber-950/95 dark:text-amber-100",
              t.kind === "audit" && "border-indigo-300 bg-indigo-50/95 text-indigo-950 dark:border-indigo-800 dark:bg-indigo-950/95 dark:text-indigo-100",
            )}
          >
            <Icon
              className={clsx(
                "mt-0.5 h-4 w-4 shrink-0",
                t.kind === "breaker" && "text-rose-600 dark:text-rose-400",
                t.kind === "fill" && "text-emerald-600 dark:text-emerald-400",
                t.kind === "order" && "text-emerald-600 dark:text-emerald-400",
                t.kind === "opportunity" && "text-blue-600 dark:text-blue-400",
                t.kind === "macro" && "text-amber-600 dark:text-amber-400",
                t.kind === "audit" && "text-indigo-600 dark:text-indigo-400",
              )}
            />
            <div className="min-w-0 flex-1">
              <div className="text-xs font-bold leading-tight">{t.title}</div>
              <div className="mt-0.5 text-[11px] leading-snug opacity-85 line-clamp-2">{t.detail}</div>
              {t.ticker && onSelectTicker && (
                <div className="mt-1 text-[10px] font-semibold text-blue-600">
                  Clic para abrir gráfico de {t.ticker} →
                </div>
              )}
            </div>
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onDismiss(t.id);
              }}
              className="rounded p-0.5 text-slate-400 hover:bg-black/5 hover:text-slate-700"
              aria-label="Cerrar notificación"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
