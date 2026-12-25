"use client";

import {
  Area,
  AreaChart,
  ReferenceLine,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from "recharts";
import type { components } from "@/lib/api-client";

// The pieces the finished-game timeline and the live view both draw.

type Point = components["schemas"]["WinProbabilityPoint"];
type Team = { abbreviation: string; full_name: string };

// Map a home win probability (0–1) to a font size for each team's name: the favored team grows,
// the other shrinks — the NBA 2K "sim" effect. Even at a tossup both read clearly.
function nameSize(prob: number): string {
  return `${(1.05 + Math.max(0, prob - 0.5) * 2.4).toFixed(2)}rem`;
}

function TeamName({
  team,
  winProb,
  favored,
}: {
  team: Team;
  winProb: number;
  favored: boolean;
}) {
  return (
    <>
      <div
        className={`font-bold leading-none transition-all duration-200 ${
          favored ? "text-emerald-400" : "text-zinc-500"
        }`}
        style={{ fontSize: nameSize(winProb) }}
      >
        {team.abbreviation}
      </div>
      <div className="text-xs text-zinc-500 mt-1">{team.full_name}</div>
    </>
  );
}

/** 2K-style scoreboard: the favored team's name grows with its win probability. */
export function WinProbabilityScoreboard({
  home,
  away,
  point,
}: {
  home: Team;
  away: Team;
  point: Point;
}) {
  const homeProb = point.home_win_prob;
  const homeFavored = homeProb >= 0.5;
  return (
    <>
      <div className="flex items-end justify-between gap-3">
        <div className="flex-1 text-left">
          <TeamName team={home} winProb={homeProb} favored={homeFavored} />
        </div>
        <div className="text-center shrink-0">
          <div className="font-mono text-2xl text-zinc-100">
            {point.home_score}–{point.away_score}
          </div>
          <div className="text-xs text-zinc-500">
            {point.period > 4 ? `OT${point.period - 4}` : `Q${point.period}`} · {point.clock}
          </div>
        </div>
        <div className="flex-1 text-right">
          <TeamName team={away} winProb={1 - homeProb} favored={!homeFavored} />
        </div>
      </div>

      <div className="text-center text-sm text-zinc-400">
        <span className="font-mono font-semibold text-emerald-400">
          {(homeProb * 100).toFixed(1)}%
        </span>{" "}
        {home.abbreviation} win probability
      </div>
    </>
  );
}

/** Home win probability over time, with an optional marker at one moment. */
export function WinProbabilityChart({
  homeWinProbs,
  marker,
}: {
  homeWinProbs: number[];
  marker?: number;
}) {
  const chartData = homeWinProbs.map((p, i) => ({ i, wp: p * 100 }));
  return (
    <div className="h-40">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={chartData} margin={{ top: 6, right: 6, bottom: 0, left: -24 }}>
          <defs>
            <linearGradient id="wpFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#34d399" stopOpacity={0.35} />
              <stop offset="100%" stopColor="#34d399" stopOpacity={0.02} />
            </linearGradient>
          </defs>
          <XAxis dataKey="i" type="number" domain={[0, chartData.length - 1]} hide />
          <YAxis domain={[0, 100]} tick={{ fill: "#71717a", fontSize: 11 }} width={34} />
          <ReferenceLine y={50} stroke="#52525b" strokeDasharray="3 3" />
          {marker !== undefined && <ReferenceLine x={marker} stroke="#e4e4e7" strokeWidth={1} />}
          <Area
            type="monotone"
            dataKey="wp"
            stroke="#34d399"
            strokeWidth={2}
            fill="url(#wpFill)"
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

/** The model's "thinking" at one moment. */
export function WinProbabilityDrivers({ point }: { point: Point }) {
  return (
    <div className="space-y-1.5 border-t border-zinc-800 pt-3">
      <div className="text-xs text-zinc-500">What the model sees now</div>
      {point.drivers.map((d) => (
        <div key={d.label} className="flex items-center gap-2 text-sm">
          <span className="w-28 shrink-0 text-zinc-400">{d.label}</span>
          <span className="w-16 shrink-0 font-mono text-zinc-300">{d.value}</span>
          <span
            className={`font-mono text-xs ${
              d.direction === "up" ? "text-emerald-400" : "text-rose-400"
            }`}
          >
            {d.direction === "up" ? "▲" : "▼"} {d.contribution * 100 >= 0 ? "+" : ""}
            {(d.contribution * 100).toFixed(1)}%
          </span>
        </div>
      ))}
      {point.description && (
        <p className="text-xs text-zinc-500 pt-1 italic">{point.description}</p>
      )}
    </div>
  );
}
