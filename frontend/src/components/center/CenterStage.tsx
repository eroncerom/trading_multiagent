"use client";

import React, { useState, useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LiveMarketScannerGrid } from "./LiveMarketScannerGrid";
import { InstantActionView } from "./InstantActionView";
import { useCandles, useOpportunities } from "@/hooks/useTradingData";
import { api } from "@/lib/api";
import type { CandleInterval, PositionItem } from "@/types/trading";

interface CenterStageProps {
  activePositions?: PositionItem[];
  requestedTicker?: { ticker: string; nonce: number } | null;
}

export function CenterStage({ activePositions = [], requestedTicker = null }: CenterStageProps = {}) {
  const qc = useQueryClient();
  const opportunitiesQ = useOpportunities();

  const opportunities = opportunitiesQ.data?.opportunities || [];
  const marketWatch = opportunitiesQ.data?.market_watch || [];

  // Ticker seleccionado para ver gráfico (o el primero con oportunidad activa)
  const [selectedTicker, setSelectedTicker] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"RADAR" | "CHART">("RADAR");
  const [candleInterval, setCandleInterval] = useState<CandleInterval>("1d");

  // Preseleccionar el primer ticker relevante sin forzar la vista del gráfico
  useEffect(() => {
    if (opportunities.length > 0 && !selectedTicker) {
      setSelectedTicker(opportunities[0].ticker);
    }
  }, [opportunities.length, selectedTicker]);

  // Saltar al gráfico cuando el usuario clica una posición abierta o un toast en vivo
  useEffect(() => {
    if (requestedTicker?.ticker) {
      setSelectedTicker(requestedTicker.ticker.toUpperCase());
      setViewMode("CHART");
    }
  }, [requestedTicker]);

  const activeOppForSelected = opportunities.find((o) => o.ticker === selectedTicker);
  const activePosForSelected = activePositions.find(
    (p) => p.symbol.toUpperCase() === (selectedTicker || "").toUpperCase(),
  );
  const candlesQ = useCandles(selectedTicker, viewMode === "CHART", candleInterval);

  // Mutaciones de 1 clic
  const scanNowMutation = useMutation({
    mutationFn: (forceTest: boolean) => api.scanNow(forceTest),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      qc.invalidateQueries({ queryKey: ["scanner-status"] });
    },
  });

  const approveMutation = useMutation({
    mutationFn: (ticker: string) => api.approveOpportunity(ticker),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      qc.invalidateQueries({ queryKey: ["live-summary"] });
      qc.invalidateQueries({ queryKey: ["scanner-status"] });
      setViewMode("RADAR");
    },
  });

  const dismissMutation = useMutation({
    mutationFn: (ticker: string) => api.dismissOpportunity(ticker),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      setViewMode("RADAR");
    },
  });

  const adviceMutation = useMutation({
    mutationFn: (ticker: string) => api.requestAiAdvice(ticker),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunities"] });
    },
  });

  const handleSelectTicker = (ticker: string) => {
    setSelectedTicker(ticker);
    setViewMode("CHART");
  };

  return (
    <div className="h-full w-full flex flex-col min-h-0">
      <div className={viewMode === "RADAR" ? "h-full w-full flex flex-col min-h-0" : "hidden"}>
        <LiveMarketScannerGrid
          marketWatch={marketWatch}
          selectedTicker={selectedTicker}
          onSelectTicker={handleSelectTicker}
          onScanNow={(force) => scanNowMutation.mutate(force)}
          isScanning={scanNowMutation.isPending}
        />
      </div>
      {viewMode === "CHART" && (
        <InstantActionView
          ticker={selectedTicker || "NVDA"}
          interval={candleInterval}
          onIntervalChange={setCandleInterval}
          candleData={candlesQ.data}
          isLoadingCandles={candlesQ.isLoading}
          isFetchingCandles={candlesQ.isFetching}
          onRefreshCandles={() => candlesQ.refetch()}
          candlesError={
            candlesQ.isError
              ? candlesQ.error instanceof Error
                ? candlesQ.error.message
                : "Error al cargar las velas históricas"
              : null
          }
          opportunity={activeOppForSelected}
          activePosition={activePosForSelected}
          totalAssets={marketWatch.length}
          onBackToRadar={() => setViewMode("RADAR")}
          onApprove={(t) => approveMutation.mutate(t)}
          onDismiss={(t) => dismissMutation.mutate(t)}
          onRequestAdvice={(t) => adviceMutation.mutate(t)}
          isApproving={approveMutation.isPending}
          isDismissing={dismissMutation.isPending}
        />
      )}
    </div>
  );
}
