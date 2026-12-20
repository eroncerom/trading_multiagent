"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";

export type DeskTheme = "light" | "dark";

interface DeskThemeContextValue {
  theme: DeskTheme;
  isDark: boolean;
  toggleTheme: () => void;
  setTheme: (next: DeskTheme) => void;
}

const DeskThemeContext = createContext<DeskThemeContextValue>({
  theme: "light",
  isDark: false,
  toggleTheme: () => {},
  setTheme: () => {},
});

export function DeskThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<DeskTheme>("light");

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem("quant_desk_theme");
      if (saved === "dark" || saved === "light") {
        setThemeState(saved);
        document.documentElement.classList.toggle("dark", saved === "dark");
      }
    } catch {
      // Ignore storage access errors
    }
  }, []);

  const setTheme = useCallback((next: DeskTheme) => {
    setThemeState(next);
    if (typeof document !== "undefined") {
      document.documentElement.classList.toggle("dark", next === "dark");
    }
    try {
      window.localStorage.setItem("quant_desk_theme", next);
    } catch {
      // Ignore storage errors
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme(theme === "dark" ? "light" : "dark");
  }, [theme, setTheme]);

  return React.createElement(
    DeskThemeContext.Provider,
    { value: { theme, isDark: theme === "dark", toggleTheme, setTheme } },
    children
  );
}

export function useDeskTheme() {
  return useContext(DeskThemeContext);
}
