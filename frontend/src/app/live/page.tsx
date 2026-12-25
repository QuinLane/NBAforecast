"use client";

import Link from "next/link";
import { useLiveGames, type LiveGameState } from "@/lib/hooks";

function summary(game: LiveGameState): string {
  if (game.status === "live" && game.stale) return "Updates paused";
  if (game.status !== "live" || !game.point) return game.status_text;
  return `${game.home_team.abbreviation} ${(game.point.home_win_prob * 100).toFixed(0)}%`;
}

export default function LivePage() {
  const { data: games, isPending, isError } = useLiveGames();

  return (
    <main className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <h1 className="text-2xl font-bold tracking-tight">Live</h1>

      {isPending && <div className="h-14 rounded-lg bg-zinc-800/50 animate-pulse" />}
      {isError && <p className="text-zinc-400">Live updates are unavailable right now.</p>}
      {games?.length === 0 && (
        <p className="text-zinc-400">
          No games right now. Finished games have a win-probability timeline on their{" "}
          <Link href="/games" className="underline">
            game page
          </Link>
          .
        </p>
      )}

      <ul className="space-y-1" aria-label="Live games">
        {games?.map((game) => (
          <li key={game.game_id}>
            <Link
              href={`/live/${game.game_id}`}
              className="flex items-center justify-between px-4 py-3 rounded-lg border border-zinc-800 bg-zinc-900/50 hover:bg-zinc-800/60 transition-colors text-sm"
            >
              <span className="font-medium">
                {game.home_team.abbreviation} vs {game.away_team.abbreviation}
                {game.mode === "replay" && (
                  <span className="ml-2 text-xs text-sky-300">Replay</span>
                )}
              </span>
              <span className="flex items-center gap-3">
                {game.point && (
                  <span className="font-mono">
                    {game.point.home_score}–{game.point.away_score}
                  </span>
                )}
                <span className="text-xs text-zinc-400">{summary(game)}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}
