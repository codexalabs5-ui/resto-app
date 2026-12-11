import { useQueryClient } from "@tanstack/react-query";
import { useAudioPlayer } from "expo-audio";
import { useEffect, useRef, useState } from "react";
import { Platform } from "react-native";

import { BASE } from "@/src/api";
import type { Ticket } from "@/src/orders";

const LIVE_EVENTS = ["ticket_created", "ticket_updated", "presence"];
export const POLL_MS = 5000; // fallback when the live stream isn't connected (and always on native)

// Server-sent events on web (the session cookie authenticates the stream). Each event only says
// "something changed", so we refetch the given queries through the normal scoped endpoints.
// Native apps have no EventSource, so they poll instead. Returns whether the stream is connected.
export function useLiveUpdates(queryKeys: string[][]): boolean {
  const qc = useQueryClient();
  const [connected, setConnected] = useState(false);
  const keys = JSON.stringify(queryKeys);
  useEffect(() => {
    if (Platform.OS !== "web" || typeof EventSource === "undefined") return;
    const es = new EventSource(`${BASE}/live/stream`, { withCredentials: true });
    const refresh = () => (JSON.parse(keys) as string[][]).forEach((k) => void qc.invalidateQueries({ queryKey: k }));
    es.addEventListener("ready", () => {
      setConnected(true);
      refresh(); // catch up on anything missed while reconnecting
    });
    LIVE_EVENTS.forEach((e) => es.addEventListener(e, refresh));
    es.onerror = () => setConnected(false); // the browser retries on its own
    return () => es.close();
  }, [keys, qc]);
  return connected;
}

// Plays a chime whenever an id we haven't seen before shows up (not on first load):
// new tickets on the counter board, join requests for the host, the staff confirmation queue.
export function useChime(ids: string[] | undefined) {
  const player = useAudioPlayer(require("../assets/sounds/new-ticket.wav"));
  const seen = useRef<Set<string> | null>(null);
  const joined = ids?.join(",");
  useEffect(() => {
    if (joined === undefined) return;
    const list = joined ? joined.split(",") : [];
    const fresh = seen.current ? list.filter((id) => !seen.current!.has(id)) : [];
    seen.current = new Set([...(seen.current ?? []), ...list]);
    if (fresh.length) {
      try {
        void player.seekTo(0);
        player.play();
      } catch {
        // Browsers block audio until the page has been tapped once; the new card still appears.
      }
    }
  }, [joined, player]);
}

export function useNewTicketAlert(tickets: Ticket[] | undefined) {
  useChime(tickets?.filter((t) => t.status === "new").map((t) => t.id));
}
