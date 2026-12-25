"use client";

import Link from "next/link";
import { TeamLogo } from "@/components/nba-images";
import { useGameBoxScore } from "@/lib/hooks";
import type { components } from "@/lib/api-client/schema";

type BoxScoreTeam = components["schemas"]["BoxScoreTeam"];
type BoxScorePlayerLine = components["schemas"]["BoxScorePlayerLine"];

/** Per-stat maxima across both teams — used to highlight the game's top performer per column. */
type Maxes = Record<"pts" | "reb" | "ast" | "stl" | "blk" | "fg3m" | "plus_minus", number>;

function plusMinus(value: number | null): string {
  if (value == null) return "—";
  return value > 0 ? `+${value}` : `${value}`;
}

/** Magenta accent when this value ties the game-wide max for its stat (and the max is non-zero). */
function leadClass(value: number | null, max: number, base: string): string {
  return value != null && max > 0 && value === max ? "text-brand font-semibold" : base;
}

function TeamBox({ side, maxes }: { side: BoxScoreTeam; maxes: Maxes }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <TeamLogo teamId={side.team.team_id} name={side.team.full_name} className="size-6" />
        <Link
          href={`/teams/${side.team.team_id}`}
          className="font-semibold text-sm text-foreground hover:text-brand transition-colors"
        >
          {side.team.full_name}
        </Link>
        <span className="text-xs text-muted-foreground">
          {side.pts} pts · {side.reb} reb · {side.ast} ast
        </span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[560px] text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground border-b border-border">
              <th className="py-1.5 pr-2 font-medium">Player</th>
              <th className="py-1.5 px-2 font-medium text-right">MIN</th>
              <th className="py-1.5 px-2 font-medium text-right">PTS</th>
              <th className="py-1.5 px-2 font-medium text-right">REB</th>
              <th className="py-1.5 px-2 font-medium text-right">AST</th>
              <th className="py-1.5 px-2 font-medium text-right">STL</th>
              <th className="py-1.5 px-2 font-medium text-right">BLK</th>
              <th className="py-1.5 px-2 font-medium text-right">TOV</th>
              <th className="py-1.5 px-2 font-medium text-right">FG</th>
              <th className="py-1.5 px-2 font-medium text-right">3P</th>
              <th className="py-1.5 px-2 font-medium text-right">FT</th>
              <th className="py-1.5 pl-2 font-medium text-right">+/-</th>
            </tr>
          </thead>
          <tbody className="font-mono tabular-nums">
            {side.players.map((p: BoxScorePlayerLine) => (
              <tr key={p.player_id} className="border-b border-border/50 hover:bg-accent/40">
                <td className="py-1.5 pr-2 font-sans whitespace-nowrap">
                  <Link
                    href={`/players/${p.player_id}`}
                    className="hover:text-brand text-foreground transition-colors"
                  >
                    {p.full_name ?? `#${p.player_id}`}
                  </Link>
                  {p.started && <span className="text-positive/70 ml-1">•</span>}
                </td>
                <td className="py-1.5 px-2 text-right text-muted-foreground">
                  {p.min == null ? "—" : p.min.toFixed(0)}
                </td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.pts, maxes.pts, "text-foreground font-semibold")}`}>
                  {p.pts}
                </td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.reb, maxes.reb, "")}`}>{p.reb}</td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.ast, maxes.ast, "")}`}>{p.ast}</td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.stl, maxes.stl, "text-muted-foreground")}`}>{p.stl}</td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.blk, maxes.blk, "text-muted-foreground")}`}>{p.blk}</td>
                <td className="py-1.5 px-2 text-right text-muted-foreground">{p.tov}</td>
                <td className="py-1.5 px-2 text-right text-muted-foreground">
                  {p.fgm}-{p.fga}
                </td>
                <td className={`py-1.5 px-2 text-right ${leadClass(p.fg3m, maxes.fg3m, "text-muted-foreground")}`}>
                  {p.fg3m}-{p.fg3a}
                </td>
                <td className="py-1.5 px-2 text-right text-muted-foreground">
                  {p.ftm}-{p.fta}
                </td>
                <td className={`py-1.5 pl-2 text-right ${leadClass(p.plus_minus, maxes.plus_minus, "text-muted-foreground")}`}>
                  {plusMinus(p.plus_minus)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

/** Full box score for a played game. Renders nothing until the box score is available. */
export function GameBoxScore({ gameId, enabled }: { gameId: string; enabled: boolean }) {
  const { data, isPending, isError } = useGameBoxScore(gameId, enabled);

  if (!enabled || isError) return null; // not played yet / 404 — nothing to show
  if (isPending) {
    return <div className="h-40 rounded-xl bg-muted/40 animate-pulse" />;
  }
  if (!data) return null;

  const all = [...data.home.players, ...data.away.players];
  const maxOf = (pick: (p: BoxScorePlayerLine) => number | null): number =>
    all.reduce((m, p) => Math.max(m, pick(p) ?? Number.NEGATIVE_INFINITY), Number.NEGATIVE_INFINITY);
  const maxes: Maxes = {
    pts: maxOf((p) => p.pts),
    reb: maxOf((p) => p.reb),
    ast: maxOf((p) => p.ast),
    stl: maxOf((p) => p.stl),
    blk: maxOf((p) => p.blk),
    fg3m: maxOf((p) => p.fg3m),
    plus_minus: maxOf((p) => p.plus_minus),
  };

  return (
    <section className="space-y-4">
      <h2 className="text-sm font-semibold text-foreground">Box score</h2>
      <TeamBox side={data.away} maxes={maxes} />
      <TeamBox side={data.home} maxes={maxes} />
      <p className="text-xs text-muted-foreground">
        <span className="text-positive/70">•</span> starter · FG/3P/FT shown as made–attempted ·{" "}
        <span className="text-brand">magenta</span> = game high.
      </p>
    </section>
  );
}
