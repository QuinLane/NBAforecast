"use client";

import { useState } from "react";
import Link from "next/link";
import { PlayerHeadshot } from "@/components/nba-images";
import { SortHeader } from "@/components/sort-header";
import {
  useStatsLeaderboard,
  type LeaderboardStat,
  type SortDirection,
} from "@/lib/hooks";

const PAGE_SIZE = 25;

// Sortable stat columns (must match the backend whitelist). Order = table column order.
const STAT_COLUMNS: { key: LeaderboardStat; label: string }[] = [
  { key: "pts", label: "PTS" },
  { key: "reb", label: "REB" },
  { key: "ast", label: "AST" },
  { key: "stl", label: "STL" },
  { key: "blk", label: "BLK" },
  { key: "fg3m", label: "3PM" },
];

export default function LeaderboardsPage() {
  const [stat, setStat] = useState<LeaderboardStat>("pts");
  const [direction, setDirection] = useState<SortDirection>("desc");
  const [page, setPage] = useState(1);
  const { data, isPending, isError } = useStatsLeaderboard({
    stat,
    direction,
    page,
    page_size: PAGE_SIZE,
  });

  // Click a stat header: switch to it (desc) or, if already active, flip the direction.
  function handleSort(key: LeaderboardStat) {
    if (key === stat) {
      setDirection((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setStat(key);
      setDirection("desc");
    }
    setPage(1);
  }

  return (
    <main className="max-w-3xl mx-auto px-4 py-8 space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold tracking-tight">Leaderboards</h1>
        <p className="text-sm text-muted-foreground">
          Per-game averages across the loaded seasons. Click a stat to sort by it; click again to
          reverse.
        </p>
      </div>

      {isPending && (
        <div className="space-y-2">
          {Array.from({ length: 10 }).map((_, i) => (
            <div key={i} className="h-11 rounded-lg bg-muted/50 animate-pulse" />
          ))}
        </div>
      )}

      {isError && (
        <p className="text-muted-foreground">
          Could not load the leaderboard. Is the backend running?
        </p>
      )}

      {data && data.items.length > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground border-b border-border">
                  <th className="py-2 pr-2 font-medium">#</th>
                  <th className="py-2 pr-2 font-medium">Player</th>
                  <th className="py-2 px-2 font-medium text-right">GP</th>
                  <th className="py-2 px-2 font-medium text-right">MIN</th>
                  {STAT_COLUMNS.map((c) => (
                    <SortHeader
                      key={c.key}
                      label={c.label}
                      active={stat === c.key}
                      direction={direction}
                      onSort={() => handleSort(c.key)}
                    />
                  ))}
                </tr>
              </thead>
              <tbody className="font-mono tabular-nums">
                {data.items.map((entry, i) => (
                  <tr
                    key={entry.player_id}
                    className="border-b border-border/50 hover:bg-accent/40"
                  >
                    <td className="py-2 pr-2 text-muted-foreground/70">
                      {(page - 1) * PAGE_SIZE + i + 1}
                    </td>
                    <td className="py-2 pr-2 font-sans">
                      <Link
                        href={`/players/${entry.player_id}`}
                        className="inline-flex items-center gap-2 hover:text-brand transition-colors"
                      >
                        <PlayerHeadshot
                          playerId={entry.player_id}
                          name={entry.full_name ?? ""}
                          className="size-7"
                        />
                        {entry.full_name ?? `Player ${entry.player_id}`}
                      </Link>
                    </td>
                    <td className="py-2 px-2 text-right text-muted-foreground/70">
                      {entry.games_played}
                    </td>
                    <td className="py-2 px-2 text-right text-muted-foreground">
                      {entry.min == null ? "—" : entry.min.toFixed(1)}
                    </td>
                    {STAT_COLUMNS.map((c) => (
                      <td
                        key={c.key}
                        className={`py-2 px-2 text-right ${
                          stat === c.key
                            ? "text-brand font-semibold"
                            : "text-foreground"
                        }`}
                      >
                        {entry[c.key].toFixed(1)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {data.total > PAGE_SIZE && (
            <div className="flex items-center justify-between pt-2">
              <button
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                disabled={page === 1}
                className="text-sm text-muted-foreground hover:text-foreground disabled:opacity-40 transition-colors"
              >
                ← Previous
              </button>
              <span className="text-xs text-muted-foreground/70">
                Page {page} of {Math.ceil(data.total / PAGE_SIZE)}
              </span>
              <button
                onClick={() => setPage((p) => p + 1)}
                disabled={page * PAGE_SIZE >= data.total}
                className="text-sm text-muted-foreground hover:text-foreground disabled:opacity-40 transition-colors"
              >
                Next →
              </button>
            </div>
          )}
        </>
      )}
    </main>
  );
}
