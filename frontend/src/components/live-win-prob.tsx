"use client";

import {
  WinProbabilityChart,
  WinProbabilityDrivers,
  WinProbabilityScoreboard,
} from "@/components/win-probability-view";
import { useLiveWinProb, type LiveConnection, type LiveGameState } from "@/lib/hooks";

function badge(state: LiveGameState, connection: LiveConnection): string {
  if (state.status === "final") return "Final";
  if (state.status === "postponed") return "Postponed";
  if (connection === "lost") return "Reconnecting…";
  if (state.stale) return "Updates paused";
  return state.status === "live" ? "Live" : state.status_text;
}

/** One game's win probability, updated by the server as the game goes on. */
export function LiveWinProb({ gameId }: { gameId: string }) {
  const { state, homeWinProbs, connection } = useLiveWinProb(gameId);

  if (!state) {
    return connection === "lost" ? (
      <p className="text-zinc-400">No live data for this game right now. Still trying…</p>
    ) : (
      <div className="h-72 rounded-xl bg-zinc-800/40 animate-pulse" />
    );
  }

  const { home_team: home, away_team: away, point } = state;
  const label = badge(state, connection);

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <h1 className="text-sm font-semibold text-zinc-300">
          {home.abbreviation} vs {away.abbreviation}
        </h1>
        <div className="flex gap-2 text-xs">
          {state.mode === "replay" && (
            <span className="px-2 py-0.5 rounded-full bg-sky-900/40 text-sky-300">
              Replay of a finished game
            </span>
          )}
          <span
            role="status"
            className={`px-2 py-0.5 rounded-full ${
              label === "Live"
                ? "bg-emerald-900/40 text-emerald-400"
                : "bg-zinc-700 text-zinc-300"
            }`}
          >
            {label}
          </span>
        </div>
      </div>

      {point ? (
        <>
          <WinProbabilityScoreboard home={home} away={away} point={point} />
          <WinProbabilityChart homeWinProbs={homeWinProbs} />
          <p className="text-xs text-zinc-600">The curve starts when you opened this page.</p>
          {state.status === "live" && <WinProbabilityDrivers point={point} />}
        </>
      ) : (
        <p className="text-sm text-zinc-400">The game has not started yet.</p>
      )}

      <p className="text-xs text-zinc-600">
        Estimated from the score, the clock and the period only: the model does not know which
        teams are playing.
      </p>
    </section>
  );
}
