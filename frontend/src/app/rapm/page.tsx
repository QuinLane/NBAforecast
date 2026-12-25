"use client";

import { useState } from "react";
import Link from "next/link";
import { PlayerHeadshot } from "@/components/nba-images";
import { SortHeader } from "@/components/sort-header";
import { useRapmLeaderboard, type RapmSort, type RapmDirection } from "@/lib/hooks";

const PAGE_SIZE = 25;

// Sortable columns → their table label. Order = table column order.
const SORT_COLUMNS: { key: RapmSort; label: string }[] = [
  { key: "orapm", label: "ORAPM" },
  { key: "drapm", label: "DRAPM" },
  { key: "rapm", label: "RAPM" },
  { key: "possessions", label: "Poss." },
];

// Possessions = sample size, not quality: ridge shrinkage tames small samples but can't
// eliminate their noise, so the board filters to a minimum sample by default.
const MIN_POSS_CHOICES = [
  { value: 0, label: "All players" },
  { value: 500, label: "500+ poss." },
  { value: 1000, label: "1,000+ poss." },
  { value: 2500, label: "2,500+ poss." },
];

function fmt(value: number | null | undefined): string {
  return value == null ? "—" : value.toFixed(2);
}

export default function RapmPage() {
  const [sort, setSort] = useState<RapmSort>("rapm");
  const [direction, setDirection] = useState<RapmDirection>("desc");
  const [minPoss, setMinPoss] = useState(1000);
  const [page, setPage] = useState(1);
  const { data, isPending, isError } = useRapmLeaderboard({
    sort,
    direction,
    min_poss: minPoss,
    page,
    page_size: PAGE_SIZE,
  });

  function handleSort(key: RapmSort) {
    if (key === sort) {
      setDirection((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSort(key);
      setDirection("desc");
    }
    setPage(1);
  }

  return (
    <main className="max-w-3xl mx-auto px-4 py-8 space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold tracking-tight">RAPM leaderboard</h1>
        <p className="text-sm text-muted-foreground">
          Regularized Adjusted Plus-Minus — a player&apos;s point-differential impact per 100
          possessions, split into offense (ORAPM) and defense (DRAPM), from the latest snapshot.
          Click a column to sort; click again to reverse.
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-end gap-3">
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          Min. sample
          <select
            value={minPoss}
            onChange={(e) => {
              setMinPoss(Number(e.target.value));
              setPage(1);
            }}
            className="bg-card border border-border rounded-md px-2 py-1 text-sm text-foreground"
          >
            {MIN_POSS_CHOICES.map(({ value, label }) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="text-xs text-muted-foreground/70">
        Poss. is the sample behind a rating, not part of it — small samples stay noisy even
        after regularization, so low-possession players are hidden by default.
      </p>

      {isPending && (
        <div className="space-y-2">
          {Array.from({ length: 10 }).map((_, i) => (
            <div key={i} className="h-11 rounded-lg bg-muted/50 animate-pulse" />
          ))}
        </div>
      )}

      {isError && (
        <p className="text-muted-foreground">
          Could not load the RAPM leaderboard. Is the backend running with RAPM snapshots computed?
        </p>
      )}

      {data && data.items.length === 0 && (
        <p className="text-muted-foreground text-sm">
          No RAPM snapshots yet. Run the RAPM refresh once possessions are ingested.
        </p>
      )}

      {data && data.items.length > 0 && (
        <>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-muted-foreground border-b border-border">
                <th className="py-2 pr-2 font-medium">#</th>
                <th className="py-2 pr-2 font-medium">Player</th>
                {SORT_COLUMNS.map((c) => (
                  <SortHeader
                    key={c.key}
                    label={c.label}
                    active={sort === c.key}
                    direction={direction}
                    onSort={() => handleSort(c.key)}
                  />
                ))}
              </tr>
            </thead>
            <tbody>
              {data.items.map((entry, i) => (
                <tr
                  key={entry.player_id}
                  className="border-b border-border/50 hover:bg-accent/40"
                >
                  <td className="py-2 pr-2 text-muted-foreground/70 tabular-nums">
                    {(page - 1) * PAGE_SIZE + i + 1}
                  </td>
                  <td className="py-2 pr-2">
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
                  {SORT_COLUMNS.map((c) => (
                    <td
                      key={c.key}
                      className={`py-2 px-2 text-right font-mono tabular-nums ${
                        sort === c.key
                          ? "text-brand font-semibold"
                          : c.key === "possessions"
                            ? "text-muted-foreground/70"
                            : "text-foreground"
                      }`}
                    >
                      {c.key === "possessions"
                        ? (entry.possessions ?? "—")
                        : fmt(entry[c.key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>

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
