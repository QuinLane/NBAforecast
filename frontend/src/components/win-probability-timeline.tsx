"use client";

import { useEffect, useMemo, useState } from "react";
import {
  WinProbabilityChart,
  WinProbabilityDrivers,
  WinProbabilityScoreboard,
} from "@/components/win-probability-view";
import { useGameWinProbability } from "@/lib/hooks";

const SPEEDS = [0.5, 1, 2, 4] as const;
const BASE_MS_PER_POINT = 220; // playback cadence at 1x

export function WinProbabilityTimeline({
  gameId,
  enabled,
}: {
  gameId: string;
  enabled: boolean;
}) {
  const { data, isPending, isError } = useGameWinProbability(gameId, enabled);
  const points = useMemo(() => data?.points ?? [], [data]);

  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1);

  // Advance during playback; stop at the final moment.
  useEffect(() => {
    if (!playing || points.length === 0) return;
    const id = setInterval(() => {
      setIndex((i) => {
        if (i >= points.length - 1) {
          setPlaying(false);
          return i;
        }
        return i + 1;
      });
    }, BASE_MS_PER_POINT / speed);
    return () => clearInterval(id);
  }, [playing, speed, points.length]);

  const homeWinProbs = useMemo(() => points.map((p) => p.home_win_prob), [points]);

  if (!enabled || isError) return null;
  if (isPending) {
    return <div className="h-72 rounded-xl bg-zinc-800/40 animate-pulse" />;
  }
  if (!data || points.length === 0) return null;

  const current = points[Math.min(index, points.length - 1)];
  const atEnd = index >= points.length - 1;

  const togglePlay = () => {
    if (atEnd) setIndex(0); // restart from tip-off
    setPlaying((p) => !p);
  };

  return (
    <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4 space-y-3">
      <h2 className="text-sm font-semibold text-zinc-300">Win probability</h2>

      <WinProbabilityScoreboard home={data.home_team} away={data.away_team} point={current} />

      <WinProbabilityChart homeWinProbs={homeWinProbs} marker={index} />

      {/* Playback controls */}
      <div className="flex flex-wrap items-center gap-3">
        <button
          onClick={togglePlay}
          className="rounded-full bg-zinc-200 text-zinc-900 text-sm font-medium px-4 py-1 hover:bg-white transition-colors"
        >
          {playing ? "❚❚ Pause" : atEnd ? "↻ Replay" : "▶ Play"}
        </button>
        <div className="flex gap-1" role="group" aria-label="Playback speed">
          {SPEEDS.map((s) => (
            <button
              key={s}
              onClick={() => setSpeed(s)}
              aria-pressed={speed === s}
              className={`text-xs px-2 py-1 rounded-full transition-colors ${
                speed === s
                  ? "bg-emerald-500/20 text-emerald-300"
                  : "text-zinc-500 hover:text-zinc-300"
              }`}
            >
              {s}×
            </button>
          ))}
        </div>
        <input
          type="range"
          min={0}
          max={points.length - 1}
          value={index}
          onChange={(e) => {
            setPlaying(false);
            setIndex(Number(e.target.value));
          }}
          aria-label="Scrub timeline"
          className="flex-1 min-w-[8rem] accent-emerald-400"
        />
      </div>

      <WinProbabilityDrivers point={current} />

      <p className="text-xs text-zinc-600">
        Win probability from the in-game model, replayed through the game&apos;s play-by-play — it
        updates as the score and clock change, built only from the game state at each moment.
      </p>
    </section>
  );
}
