import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { components } from "../api-client";
import { API_BASE_URL, apiClient } from "../api-client/client";

export type LiveGameState = components["schemas"]["LiveGameState"];

/** "lost" covers both a dropped connection and a server that has nothing for this game. */
export type LiveConnection = "connecting" | "open" | "lost";

export const liveGamesQueryKey = ["live", "games"] as const;

const LIST_REFRESH_MS = 15_000;
const REOPEN_MS = 5_000;

/** Today's games. Polled, not streamed: browsers allow only six streams per host. */
export function useLiveGames() {
  return useQuery({
    queryKey: liveGamesQueryKey,
    refetchInterval: LIST_REFRESH_MS,
    queryFn: async () => {
      const { data, error } = await apiClient.GET("/api/v1/live/games");
      if (error) throw new Error("Live games unavailable");
      return data.games;
    },
  });
}

/** One game's state, pushed by the server, and every home win probability seen so far. */
export function useLiveWinProb(gameId: string) {
  const [state, setState] = useState<LiveGameState | null>(null);
  const [homeWinProbs, setHomeWinProbs] = useState<number[]>([]);
  const [connection, setConnection] = useState<LiveConnection>("connecting");

  useEffect(() => {
    let source: EventSource;
    let reopen: ReturnType<typeof setTimeout> | undefined;
    let version = 0;

    const open = () => {
      source = new EventSource(
        `${API_BASE_URL}/api/v1/live/games/${encodeURIComponent(gameId)}/stream`,
      );
      source.onopen = () => setConnection("open");
      source.onmessage = (event: MessageEvent<string>) => {
        const next = JSON.parse(event.data) as LiveGameState;
        if (next.version < version) return;
        const isNew = next.version > version; // equal: only `stale` changed
        version = next.version;
        setState(next);
        const { point } = next;
        if (isNew && point) setHomeWinProbs((seen) => [...seen, point.home_win_prob]);
        // The server ends the stream here; left open, EventSource would reconnect forever.
        if (next.status === "final" || next.status === "postponed") source.close();
      };
      source.onerror = () => {
        setConnection("lost");
        // A dropped connection is retried by the browser; an error response is not.
        if (source.readyState === EventSource.CLOSED) reopen = setTimeout(open, REOPEN_MS);
      };
    };
    open();

    return () => {
      clearTimeout(reopen);
      source.close();
    };
  }, [gameId]);

  return { state, homeWinProbs, connection };
}
