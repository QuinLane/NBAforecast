"use client";

import { use, useState } from "react";
import Link from "next/link";
import { GameBoxScore } from "@/components/game-boxscore";
import { ModelProvenance } from "@/components/model-provenance";
import { TeamLogo } from "@/components/nba-images";
import { PredictionExplainer } from "@/components/prediction-explainer";
import { WinProbabilityTimeline } from "@/components/win-probability-timeline";
import {
  useGame,
  useGamePrediction,
  useGamePredictionFullExplanation,
} from "@/lib/hooks";
import type { components } from "@/lib/api-client";

type GameTeam = components["schemas"]["nbaforecast__api__schemas__games__TeamSummary"];

/** One side of the score box: logo + abbreviation link to the team page, name, and score. */
function TeamColumn({
  team,
  score,
  won,
}: {
  team: GameTeam;
  score: number | null;
  won: boolean;
}) {
  return (
    <div className="flex-1 text-center">
      <Link href={`/teams/${team.team_id}`} className="group inline-block">
        <TeamLogo
          teamId={team.team_id}
          name={team.full_name}
          className="size-12 mx-auto mb-1"
        />
        <div className="text-2xl font-bold transition-colors group-hover:text-brand">
          {team.abbreviation}
        </div>
        <div className="text-xs text-muted-foreground transition-colors group-hover:text-brand/80">
          {team.full_name}
        </div>
      </Link>
      {score != null && (
        <div
          className={`text-3xl font-mono mt-1 ${won ? "text-positive font-semibold" : "text-foreground"}`}
        >
          {score}
        </div>
      )}
    </div>
  );
}

export default function GameDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const [wantFull, setWantFull] = useState(false);

  const gameQ = useGame(id);
  const predQ = useGamePrediction(id);
  const fullQ = useGamePredictionFullExplanation(wantFull ? id : "");

  const game = gameQ.data;
  const prediction = predQ.data;
  const explanation = wantFull && fullQ.data ? fullQ.data.explanation : prediction?.explanation;

  // Headline the team the model actually favors, not always the home side.
  const homeFavored = (prediction?.win_prob ?? 0.5) >= 0.5;
  const favoredProb = prediction
    ? homeFavored
      ? prediction.win_prob
      : 1 - prediction.win_prob
    : null;
  const favoredName =
    (homeFavored ? game?.home_team.full_name : game?.away_team.full_name) ??
    (homeFavored ? "the home team" : "the away team");
  const otherName =
    (homeFavored ? game?.away_team.full_name : game?.home_team.full_name) ??
    (homeFavored ? "the away team" : "the home team");

  if (gameQ.isError) {
    return (
      <main className="p-8 text-center text-muted-foreground">
        Game not found.{" "}
        <Link href="/games" className="underline">
          Back to games
        </Link>
      </main>
    );
  }

  return (
    <main className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <Link
        href="/games"
        className="text-sm text-muted-foreground hover:text-foreground transition-colors"
      >
        ← All games
      </Link>

      {/* Game header */}
      {gameQ.isPending ? (
        <div className="h-24 rounded-xl bg-muted/50 animate-pulse" />
      ) : game ? (
        (() => {
          const bothScores = game.home_score != null && game.away_score != null;
          const homeWon = bothScores && game.home_score! > game.away_score!;
          const awayWon = bothScores && game.away_score! > game.home_score!;
          const statusPill =
            game.status === "live"
              ? { label: "● Live", cls: "bg-positive/15 text-positive" }
              : game.status === "final"
                ? { label: "Final", cls: "bg-muted text-muted-foreground" }
                : { label: "Scheduled", cls: "bg-muted text-muted-foreground" };
          return (
            <section className="rounded-xl border border-border bg-card/60 p-5">
              {/* Status strip: date + game state (no more middle 'vs' column) */}
              <div className="mb-4 flex items-center justify-center gap-2 text-xs">
                <span className="text-muted-foreground">{game.game_date}</span>
                <span className={`rounded-full px-2 py-0.5 ${statusPill.cls}`}>
                  {statusPill.label}
                </span>
              </div>
              <div className="flex items-center justify-between gap-4">
                <TeamColumn team={game.home_team} score={game.home_score} won={homeWon} />
                <div className="text-muted-foreground text-sm">–</div>
                <TeamColumn team={game.away_team} score={game.away_score} won={awayWon} />
              </div>
            </section>
          );
        })()
      ) : null}

      {/* Win probability headline */}
      {predQ.isPending ? (
        <div className="h-8 w-48 rounded bg-muted/50 animate-pulse" />
      ) : prediction && favoredProb != null ? (
        <section className="space-y-2">
          <div className="text-xs uppercase tracking-wide text-muted-foreground">
            Pre-game forecast
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-4xl font-bold text-positive">
              {(favoredProb * 100).toFixed(1)}%
            </span>
            <span className="text-muted-foreground text-sm">
              chance the {homeFavored ? "home" : "away"} team{" "}
              <span className="text-foreground font-medium">{favoredName}</span>{" "}
              beats {otherName}
            </span>
          </div>
          {(prediction.margin != null || prediction.total != null) && (
            <p className="text-sm text-muted-foreground">
              {prediction.margin != null && game && (
                <>
                  Projected margin:{" "}
                  <span className="font-mono text-foreground">
                    {prediction.margin >= 0
                      ? `${game.home_team.abbreviation} by ${prediction.margin.toFixed(1)}`
                      : `${game.away_team.abbreviation} by ${Math.abs(prediction.margin).toFixed(1)}`}
                  </span>
                </>
              )}
              {prediction.margin != null && prediction.total != null && " · "}
              {prediction.total != null && (
                <>
                  projected total:{" "}
                  <span className="font-mono text-foreground">
                    {prediction.total.toFixed(0)} pts
                  </span>
                </>
              )}
            </p>
          )}
          <p className="text-xs text-muted-foreground/80 max-w-prose">
            How to read this: if this matchup were played many times from exactly these
            pre-game conditions, the model expects {favoredName} to win about{" "}
            {Math.round(favoredProb * 100)} of every 100 — built only from information
            available before tip-off. The breakdown below shows which factors moved it
            away from a 50/50 baseline.
          </p>
        </section>
      ) : predQ.isError ? (
        <p className="text-muted-foreground text-sm">Prediction unavailable.</p>
      ) : null}

      {/* PredictionExplainer */}
      {explanation ? (
        <PredictionExplainer
          explanation={explanation}
          onRequestFull={() => setWantFull(true)}
          fullLoading={wantFull && fullQ.isPending}
        />
      ) : predQ.isPending ? (
        <div className="h-64 rounded-xl bg-muted/50 animate-pulse" />
      ) : null}

      {prediction && <ModelProvenance head="game_win" featuresAsOf="tip-off" />}

      {/* In-game win-probability timeline (played games only) */}
      <WinProbabilityTimeline gameId={id} enabled={game?.status === "final"} />

      {/* Box score (played games only) */}
      <GameBoxScore gameId={id} enabled={game?.status === "final"} />
    </main>
  );
}
