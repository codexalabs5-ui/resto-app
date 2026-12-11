import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";

import { api, ApiError } from "@/src/api";
import type { TableState } from "@/src/orders";
import { storage } from "@/src/utils/storage";

export const no404Retry = (n: number, e: Error) => !(e instanceof ApiError && e.status === 404) && n < 2;

// The customer's device at one table: its device token (kept per table link) and what it may do now.
export function useTable(slug?: string, t?: string) {
  const qc = useQueryClient();
  const params = `slug=${encodeURIComponent(slug ?? "")}&t=${encodeURIComponent(t ?? "")}`;
  const storeKey = `device_${slug}_${t}`;
  const [token, setToken] = useState<string | null | undefined>(undefined); // undefined = still loading
  useEffect(() => {
    void storage.getItem(storeKey, null as string | null).then((v) => setToken(typeof v === "string" ? v : null));
  }, [storeKey]);
  const saveToken = useCallback(
    (v: string | null | undefined) => {
      if (!v) return;
      setToken(v);
      void storage.setItem(storeKey, v);
    },
    [storeKey],
  );
  const headers: Record<string, string> = token ? { "X-Device-Token": token } : {};
  const state = useQuery({
    queryKey: ["public", "session", slug, t, token],
    queryFn: () => api<TableState>(`/public/session?${params}`, { headers }),
    enabled: !!slug && !!t && token !== undefined,
    refetchInterval: 4000,
    retry: no404Retry,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["public"] });
  return { params, token, headers, saveToken, state, refresh, ready: token !== undefined };
}

export type Coords = { latitude: number; longitude: number; accuracy_m: number };

// Browser location for the presence check, or null if denied / unavailable / too slow.
// `blocked` = the browser denied location (PERMISSION_DENIED); the order then waits for staff confirmation.
export function currentLocation(): Promise<{ coords: Coords | null; blocked: boolean }> {
  const geo = globalThis.navigator?.geolocation;
  if (!geo) return Promise.resolve({ coords: null, blocked: false });
  return new Promise((resolve) =>
    geo.getCurrentPosition(
      (p) => resolve({ coords: { latitude: p.coords.latitude, longitude: p.coords.longitude, accuracy_m: Math.round(p.coords.accuracy) }, blocked: false }),
      (err) => resolve({ coords: null, blocked: err.code === 1 }),
      { enableHighAccuracy: true, timeout: 10_000, maximumAge: 60_000 },
    ),
  );
}
