"use client";

import { createContext, useContext, useMemo } from "react";

import type { AppConfig } from "@/lib/api";
import { labeler, type SensorLabeler } from "@/lib/config";

const ConfigContext = createContext<AppConfig | null>(null);

export function ConfigProvider({ value, children }: { value: AppConfig | null; children: React.ReactNode }) {
  return <ConfigContext.Provider value={value}>{children}</ConfigContext.Provider>;
}

/** Only for components rendered under a loaded config (the layout gates page content on it). */
export function useConfig(): AppConfig {
  const cfg = useContext(ConfigContext);
  if (!cfg) throw new Error("useConfig: /v1/config is not loaded");
  return cfg;
}

/** Safe outside the gate (header, sidebar): ids stay as-is without a config. */
export function useSensorLabel(): SensorLabeler {
  const cfg = useContext(ConfigContext);
  return useMemo(() => labeler(cfg), [cfg]);
}
