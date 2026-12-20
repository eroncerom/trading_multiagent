"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import clsx from "clsx";
import { BarChart3, Moon, Search, Sparkles, Sun, TrendingUp, X } from "lucide-react";
import { TICKER_NAMES } from "@/components/center/LiveMarketScannerGrid";
import { useDeskTheme } from "@/hooks/useDeskTheme";
import type { MarketWatchItem } from "@/types/trading";

interface CommandPaletteModalProps {
  isOpen: boolean;
  onClose: () => void;
  marketWatch: MarketWatchItem[];
  onSelectTicker: (ticker: string) => void;
  onOpenCopilot: () => void;
  onOpenAnalytics: () => void;
}

interface PaletteOption {
  id: string;
  kind: "command" | "ticker";
  title: string;
  subtitle: string;
  badge?: string;
  badgeCls?: string;
  action: () => void;
}

export function CommandPaletteModal({
  isOpen,
  onClose,
  marketWatch,
  onSelectTicker,
  onOpenCopilot,
  onOpenAnalytics,
}: CommandPaletteModalProps) {
  const { isDark, toggleTheme } = useDeskTheme();
  const [query, setQuery] = useState("");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (isOpen) {
      setQuery("");
      setSelectedIdx(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [isOpen]);

  const options = useMemo<PaletteOption[]>(() => {
    const q = query.trim().toLowerCase();
    const commands: PaletteOption[] = [
      {
        id: "cmd-theme",
        kind: "command",
        title: isDark ? "Cambiar a Modo Claro" : "Cambiar a Modo Oscuro Institucional",
        subtitle: "Alterna la paleta de escritorio y el gráfico TradingView",
        badge: "TEMA",
        action: () => {
          toggleTheme();
          onClose();
        },
      },
      {
        id: "cmd-analytics",
        kind: "command",
        title: "Abrir Tear Sheet & Backtest 3A",
        subtitle: "Curva de equidad, Drawdown, Profit Factor y exportación CSV",
        badge: "ANALÍTICA",
        action: () => {
          onOpenAnalytics();
          onClose();
        },
      },
      {
        id: "cmd-copilot",
        kind: "command",
        title: "Abrir Copilot Táctico IA",
        subtitle: "Briefing de mercado, régimen macro y posiciones en vivo",
        badge: "IA",
        action: () => {
          onOpenCopilot();
          onClose();
        },
      },
    ];

    const filteredCmds = q
      ? commands.filter(
          (c) => c.title.toLowerCase().includes(q) || c.subtitle.toLowerCase().includes(q),
        )
      : commands;

    const tickerMatches = marketWatch
      .filter((w) => {
        if (!q) return true;
        const sym = w.ticker.toLowerCase();
        const name = (TICKER_NAMES[w.ticker] || "").toLowerCase();
        const cl = (w.cluster_id || "").toLowerCase();
        return sym.includes(q) || name.includes(q) || cl.includes(q);
      })
      .sort((a, b) => {
        if (q) {
          const aExact = a.ticker.toLowerCase() === q ? 2 : a.ticker.toLowerCase().startsWith(q) ? 1 : 0;
          const bExact = b.ticker.toLowerCase() === q ? 2 : b.ticker.toLowerCase().startsWith(q) ? 1 : 0;
          if (aExact !== bExact) return bExact - aExact;
        }
        return (b.quant_score ?? 0) - (a.quant_score ?? 0);
      })
      .slice(0, 12)
      .map<PaletteOption>((w) => {
        const score = w.quant_score ?? 0;
        const ret = w.ret_1d_pct ?? 0;
        return {
          id: `tk-${w.ticker}`,
          kind: "ticker",
          title: `${w.ticker} · ${TICKER_NAMES[w.ticker] || w.cluster_id || "Renta Variable EE.UU."}`,
          subtitle: `$${w.price.toFixed(2)} (${ret >= 0 ? "+" : ""}${ret.toFixed(2)}%) · ${w.market_regime}`,
          badge: `Score ${score}`,
          badgeCls:
            score >= 70
              ? "bg-buy-bg text-buy"
              : score >= 50
                ? "bg-warn-bg text-warn"
                : "bg-slate-100 text-ink-soft",
          action: () => {
            onSelectTicker(w.ticker);
            onClose();
          },
        };
      });

    // Si el usuario escribe un ticker válido que no está en los 248, permitir abrir su gráfico igualmente
    const cleanSym = query.trim().toUpperCase();
    const directTickerOpt: PaletteOption[] =
      cleanSym.length >= 1 &&
      cleanSym.length <= 6 &&
      /^[A-Z.\-]+$/.test(cleanSym) &&
      !tickerMatches.some((t) => t.id === `tk-${cleanSym}`)
        ? [
            {
              id: `tk-direct-${cleanSym}`,
              kind: "ticker",
              title: `Abrir gráfico en vivo de ${cleanSym}`,
              subtitle: "Consulta directa en mercado EE.UU. (velas + análisis técnico)",
              badge: "BUSCAR",
              action: () => {
                onSelectTicker(cleanSym);
                onClose();
              },
            },
          ]
        : [];

    return [...filteredCmds, ...tickerMatches, ...directTickerOpt];
  }, [query, isDark, marketWatch, toggleTheme, onClose, onOpenAnalytics, onOpenCopilot, onSelectTicker]);

  useEffect(() => {
    setSelectedIdx(0);
  }, [query]);

  if (!isOpen) return null;

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIdx((prev) => Math.min(options.length - 1, prev + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIdx((prev) => Math.max(0, prev - 1));
    } else if (e.key === "Enter" && options[selectedIdx]) {
      e.preventDefault();
      options[selectedIdx].action();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/60 pt-[12vh] px-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-line bg-surface shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          <Search className="h-4 w-4 text-ink-soft shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Buscar ticker (ej. NVDA, AAPL, LLY), clúster o comando..."
            className="w-full bg-transparent text-sm text-ink placeholder:text-ink-soft focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-ink-soft hover:bg-slate-100 hover:text-ink"
            aria-label="Cerrar buscador"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[380px] overflow-y-auto p-2">
          {options.length === 0 ? (
            <div className="py-8 text-center text-xs text-ink-soft">
              Sin coincidencias para &ldquo;{query}&rdquo;.
            </div>
          ) : (
            options.map((opt, idx) => (
              <button
                key={opt.id}
                type="button"
                onMouseEnter={() => setSelectedIdx(idx)}
                onClick={opt.action}
                className={clsx(
                  "flex w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left transition-colors cursor-pointer",
                  idx === selectedIdx ? "bg-scan-bg text-ink" : "text-ink hover:bg-slate-50",
                )}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  {opt.kind === "command" ? (
                    opt.id === "cmd-theme" ? (
                      isDark ? <Sun className="h-4 w-4 text-amber-400 shrink-0" /> : <Moon className="h-4 w-4 text-indigo-500 shrink-0" />
                    ) : opt.id === "cmd-analytics" ? (
                      <BarChart3 className="h-4 w-4 text-emerald-500 shrink-0" />
                    ) : (
                      <Sparkles className="h-4 w-4 text-indigo-500 shrink-0" />
                    )
                  ) : (
                    <TrendingUp className="h-4 w-4 text-scan shrink-0" />
                  )}
                  <div className="min-w-0">
                    <div className="truncate text-xs font-bold">{opt.title}</div>
                    <div className="truncate text-[11px] text-ink-soft">{opt.subtitle}</div>
                  </div>
                </div>
                {opt.badge && (
                  <span
                    className={clsx(
                      "shrink-0 rounded-md px-2 py-0.5 text-[10px] font-bold num",
                      opt.badgeCls || "bg-slate-100 text-ink-soft",
                    )}
                  >
                    {opt.badge}
                  </span>
                )}
              </button>
            ))
          )}
        </div>

        <div className="flex items-center justify-between border-t border-line bg-slate-50/50 px-4 py-2 text-[10px] text-ink-soft">
          <span>↑↓ Navegar · ↵ Abrir · Esc Cerrar</span>
          <span className="font-mono">{marketWatch.length} activos en radar</span>
        </div>
      </div>
    </div>
  );
}
