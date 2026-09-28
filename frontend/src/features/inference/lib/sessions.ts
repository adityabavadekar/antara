"use client";

import { useSyncExternalStore } from "react";

import type { ColormapName } from "@/components/thermal/colormap";
import type { ViewMode } from "@/components/thermal/compare-viewport";

/** One finished run, enough to rebuild its view. Upload runs are listed but cannot reload,
 *  since the files never leave the browser session. */
export type Session = {
  id: string;
  at: string;
  source: "corpus" | "upload";
  sensor: string | null;
  t0: string | null;
  gap: number;
  size: number;
  center: [number, number] | null;
  mode: ViewMode;
  cmap: ColormapName;
  ssim: number | null;
  files?: string[];
};

const KEY = "antara.inference.sessions.v1";
const LIMIT = 8;
const EMPTY: Session[] = [];

let cache: Session[] | null = null;
const listeners = new Set<() => void>();

function read(): Session[] {
  if (cache) return cache;
  try {
    const raw = window.localStorage.getItem(KEY);
    const parsed = raw ? (JSON.parse(raw) as unknown) : [];
    cache = Array.isArray(parsed) ? (parsed as Session[]).slice(0, LIMIT) : [];
  } catch {
    // Storage blocked (private mode, policy) or corrupt: behave as empty.
    cache = [];
  }
  return cache;
}

function write(list: Session[]) {
  cache = list;
  try {
    window.localStorage.setItem(KEY, JSON.stringify(list));
  } catch {
    // Quota or policy: the in-memory list still serves this tab.
  }
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  const onStorage = (e: StorageEvent) => {
    if (e.key === KEY) {
      cache = null;
      cb();
    }
  };
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", onStorage);
  };
}

export function useSessions(): Session[] {
  return useSyncExternalStore(subscribe, read, () => EMPTY);
}

const viewKey = (s: Session) =>
  [s.source, s.sensor, s.t0, s.gap, s.size, s.center?.join(","), (s.files ?? []).join("|")].join("~");

export function addSession(s: Omit<Session, "id" | "at">) {
  const full: Session = { ...s, id: `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`, at: new Date().toISOString() };
  const rest = read().filter((x) => viewKey(x) !== viewKey(full));
  write([full, ...rest].slice(0, LIMIT));
}

export function clearSessions() {
  write([]);
}
