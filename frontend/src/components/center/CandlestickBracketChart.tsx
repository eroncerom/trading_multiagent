"use client";

import React, { useEffect, useRef } from "react";
import {
  createChart,
  IChartApi,
  ColorType,
  CandlestickSeries,
  LineSeries,
  HistogramSeries,
} from "lightweight-charts";
import type { CandleData, SmaPoint } from "@/types/trading";
import { useDeskTheme } from "@/hooks/useDeskTheme";

interface GuardianStepsOverlay {
  stage1Be?: number;
  stage2Trail?: number;
  stage3NearTp?: number;
}

interface ChartProps {
  candles: CandleData[];
  ema20Series?: SmaPoint[];
  sma50Series?: SmaPoint[];
  smaSeries: SmaPoint[];
  entryPrice?: number;
  stopLossPrice?: number;
  takeProfitPrice?: number;
  isLivePosition?: boolean;
  guardianSteps?: GuardianStepsOverlay;
  supportPrice?: number | null;
  supportTouches?: number;
  resistancePrice?: number | null;
  resistanceTouches?: number;
}

export function CandlestickBracketChart({
  candles,
  ema20Series,
  sma50Series,
  smaSeries,
  entryPrice,
  stopLossPrice,
  takeProfitPrice,
  isLivePosition = false,
  guardianSteps,
  supportPrice,
  supportTouches,
  resistancePrice,
  resistanceTouches,
}: ChartProps) {
  const { isDark } = useDeskTheme();
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);

  useEffect(() => {
    if (!chartContainerRef.current) return;

    const chart = createChart(chartContainerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: isDark ? "#111827" : "#FFFFFF" },
        textColor: isDark ? "#94A3B8" : "#475569",
        fontFamily: "var(--font-jetbrains), monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: isDark ? "#1E293B" : "#F1F5F9" },
        horzLines: { color: isDark ? "#1E293B" : "#F1F5F9" },
      },
      crosshair: {
        vertLine: { color: isDark ? "#64748B" : "#94A3B8", width: 1, style: 3 },
        horzLine: { color: isDark ? "#64748B" : "#94A3B8", width: 1, style: 3 },
      },
      timeScale: {
        borderColor: isDark ? "#334155" : "#E2E8F0",
        timeVisible: true,
      },
      rightPriceScale: {
        borderColor: isDark ? "#334155" : "#E2E8F0",
        scaleMargins: { top: 0.08, bottom: 0.24 },
      },
    });

    chartRef.current = chart;

    // 0. Serie de Volumen de Negocio en el 20% inferior
    const volumeSeries = chart.addSeries(HistogramSeries, {
      priceFormat: { type: "volume" },
      priceScaleId: "",
    });
    volumeSeries.priceScale().applyOptions({
      scaleMargins: { top: 0.8, bottom: 0 },
    });

    if (candles && candles.length > 0) {
      volumeSeries.setData(
        candles.map((c) => ({
          time: c.time as any,
          value: c.volume ?? 0,
          color: c.close >= c.open ? "rgba(5, 150, 105, 0.35)" : "rgba(225, 29, 72, 0.35)",
        })),
      );
    }

    // 1. Serie de Velas Japonesas
    const candleSeries = chart.addSeries(CandlestickSeries, {
      upColor: "#059669",
      downColor: "#E11D48",
      borderUpColor: "#059669",
      borderDownColor: "#E11D48",
      wickUpColor: "#059669",
      wickDownColor: "#E11D48",
    });

    if (candles && candles.length > 0) {
      candleSeries.setData(candles as any);
    }

    // 2. Línea EMA(20) — Tendencia Táctica Corto Plazo
    if (ema20Series && ema20Series.length > 0) {
      const ema20Line = chart.addSeries(LineSeries, {
        color: "#F59E0B",
        lineWidth: 2,
        title: "EMA 20 (Corto)",
        priceLineVisible: false,
      });
      ema20Line.setData(ema20Series as any);
    }

    // 3. Línea SMA(50) — Estructura Intermedia Swing
    if (sma50Series && sma50Series.length > 0) {
      const sma50Line = chart.addSeries(LineSeries, {
        color: "#8B5CF6",
        lineWidth: 2,
        title: "SMA 50 (Medio)",
        priceLineVisible: false,
      });
      sma50Line.setData(sma50Series as any);
    }

    // 4. Línea SMA(200) — Sesgo Estructural Anual
    if (smaSeries && smaSeries.length > 0) {
      const smaLine = chart.addSeries(LineSeries, {
        color: "#2563EB",
        lineWidth: 2,
        title: "SMA 200 (Anual)",
        priceLineVisible: false,
      });
      smaLine.setData(smaSeries as any);
    }

    // 5. Capas Horizontales OCO (Entrada, Take Profit, Stop Loss)
    if (entryPrice) {
      candleSeries.createPriceLine({
        price: entryPrice,
        color: "#2563EB",
        lineWidth: 2,
        lineStyle: 0,
        axisLabelVisible: true,
        title: `${isLivePosition ? "ENTRADA REAL" : "ENTRADA"} $${entryPrice.toFixed(2)}`,
      });
    }

    if (takeProfitPrice) {
      candleSeries.createPriceLine({
        price: takeProfitPrice,
        color: "#059669",
        lineWidth: 2,
        lineStyle: 2,
        axisLabelVisible: true,
        title: `${isLivePosition ? "TP VIVO" : "TP"} $${takeProfitPrice.toFixed(2)}`,
      });
    }

    if (stopLossPrice) {
      candleSeries.createPriceLine({
        price: stopLossPrice,
        color: "#E11D48",
        lineWidth: 2,
        lineStyle: 2,
        axisLabelVisible: true,
        title: `${isLivePosition ? "SL VIVO" : "SL"} $${stopLossPrice.toFixed(2)}`,
      });
    }

    // 5B. Escalones del Guardián 24/7 (50% BE+ / 70% Trail / 85% Casi-TP) para posiciones abiertas
    if (guardianSteps?.stage1Be) {
      candleSeries.createPriceLine({
        price: guardianSteps.stage1Be,
        color: "#0EA5E9",
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: true,
        title: `50% BE+ $${guardianSteps.stage1Be.toFixed(2)}`,
      });
    }
    if (guardianSteps?.stage2Trail) {
      candleSeries.createPriceLine({
        price: guardianSteps.stage2Trail,
        color: "#10B981",
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: false,
        title: `70% TRAIL $${guardianSteps.stage2Trail.toFixed(2)}`,
      });
    }
    if (guardianSteps?.stage3NearTp) {
      candleSeries.createPriceLine({
        price: guardianSteps.stage3NearTp,
        color: "#047857",
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: false,
        title: `85% CASI-TP $${guardianSteps.stage3NearTp.toFixed(2)}`,
      });
    }

    // 6. Zonas Estáticas de Soporte y Resistencia Chartista (Slide 8)
    if (
      supportPrice &&
      (!stopLossPrice || Math.abs(supportPrice - stopLossPrice) / supportPrice > 0.004)
    ) {
      candleSeries.createPriceLine({
        price: supportPrice,
        color: "#0D9488",
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: true,
        title: `SOPORTE $${supportPrice.toFixed(2)}${supportTouches ? ` (${supportTouches}x)` : ""}`,
      });
    }

    if (
      resistancePrice &&
      (!takeProfitPrice || Math.abs(resistancePrice - takeProfitPrice) / resistancePrice > 0.004)
    ) {
      candleSeries.createPriceLine({
        price: resistancePrice,
        color: "#D97706",
        lineWidth: 1,
        lineStyle: 3,
        axisLabelVisible: true,
        title: `RESISTENCIA $${resistancePrice.toFixed(2)}${resistanceTouches ? ` (${resistanceTouches}x)` : ""}`,
      });
    }

    chart.timeScale().fitContent();

    const handleResize = () => {
      if (chartContainerRef.current) {
        chart.applyOptions({
          width: chartContainerRef.current.clientWidth,
          height: chartContainerRef.current.clientHeight,
        });
      }
    };

    window.addEventListener("resize", handleResize);

    return () => {
      window.removeEventListener("resize", handleResize);
      chart.remove();
    };
  }, [
    candles,
    ema20Series,
    sma50Series,
    smaSeries,
    entryPrice,
    stopLossPrice,
    takeProfitPrice,
    isLivePosition,
    isDark,
    guardianSteps?.stage1Be,
    guardianSteps?.stage2Trail,
    guardianSteps?.stage3NearTp,
    supportPrice,
    supportTouches,
    resistancePrice,
    resistanceTouches,
  ]);

  return (
    <div className="h-full w-full relative">
      {/* Leyenda institucional de medias móviles superpuesta arriba a la izquierda */}
      <div className="pointer-events-none absolute left-3 top-2.5 z-10 flex flex-wrap items-center gap-3 rounded-md border border-slate-200/80 bg-white/90 px-2.5 py-1 text-[10px] font-semibold shadow-xs backdrop-blur-xs">
        <span className="flex items-center gap-1 text-amber-600">
          <span className="inline-block h-2 w-2 rounded-full bg-amber-500" />
          EMA 20 (Corto Plazo)
        </span>
        <span className="flex items-center gap-1 text-violet-600">
          <span className="inline-block h-2 w-2 rounded-full bg-violet-500" />
          SMA 50 (Medio Plazo)
        </span>
        <span className="flex items-center gap-1 text-slate-600">
          <span className="inline-block h-2 w-2 rounded-xs bg-emerald-500/50" />
          Volumen
        </span>
        <span className="flex items-center gap-1 text-blue-600">
          <span className="inline-block h-2 w-2 rounded-full bg-blue-600" />
          SMA 200 (Macro Anual)
        </span>
        <span className="flex items-center gap-1 text-emerald-700">
          <span className="inline-block h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
          AUTO 10s
        </span>
      </div>
      <div ref={chartContainerRef} className="h-full w-full" />
    </div>
  );
}
