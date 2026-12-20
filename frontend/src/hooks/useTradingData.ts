"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { CandleInterval } from "@/types/trading";

export function useScannerStatus() {
  return useQuery({
    queryKey: ["scanner-status"],
    queryFn: api.scannerStatus,
    // /ws/live empuja snapshots cada 2s; polling HTTP cada 12s solo como respaldo resiliente
    refetchInterval: 12000,
  });
}

export function useLiveSummary() {
  return useQuery({
    queryKey: ["live-summary"],
    queryFn: api.liveSummary,
    refetchInterval: 5000,
  });
}

export function useOpportunities() {
  return useQuery({
    queryKey: ["opportunities"],
    queryFn: api.listOpportunities,
    // /ws/live mantiene oportunidades y market_watch en vivo; polling 12s como fallback
    refetchInterval: 12000,
  });
}

export function useCandles(
  ticker: string | null,
  activeChart = false,
  interval: CandleInterval = "1d",
) {
  return useQuery({
    queryKey: ["candles", ticker, interval],
    queryFn: () => (ticker ? api.getCandles(ticker, 100, interval) : null),
    enabled: !!ticker && activeChart,
    staleTime: 10000,
    refetchInterval: activeChart ? 10000 : false,
    refetchIntervalInBackground: false,
  });
}

export function useAuditReports() {
  return useQuery({
    queryKey: ["audit-reports"],
    queryFn: api.getAuditReports,
    refetchInterval: 5000,
  });
}

export function useLiveAuditIntelligence() {
  return useQuery({
    queryKey: ["live-audit-intelligence"],
    queryFn: api.getLiveAuditIntelligence,
    refetchInterval: 8000,
  });
}

export function useLatestBacktest(enabled = true) {
  return useQuery({
    queryKey: ["latest-backtest"],
    queryFn: api.getLatestBacktest,
    enabled,
    staleTime: 60000,
    retry: false,
  });
}
