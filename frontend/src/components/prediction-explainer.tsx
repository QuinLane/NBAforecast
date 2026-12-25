"use client";

import { useState } from "react";
import type { components } from "@/lib/api-client";

type Explanation = components["schemas"]["Explanation"];
type Contribution = components["schemas"]["Contribution"];

const TOP_N = 5;

function formatUnits(value: number, units: Explanation["units"]): string {
  if (units === "probability_points") return `${(value * 100).toFixed(1)}%`;
  if (units === "log_odds") return `${value.toFixed(3)} log-odds`;
  return value.toFixed(2);
}

function formatContribution(value: number, units: Explanation["units"]): string {
  const sign = value >= 0 ? "+" : "";
  if (units === "probability_points") return `${sign}${(value * 100).toFixed(1)}%`;
  if (units === "log_odds") return `${sign}${value.toFixed(3)}`;
  return `${sign}${value.toFixed(2)}`;
}

/** A driver whose contribution rounds to zero at the displayed precision — hidden by default. */
function isNegligible(value: number, units: Explanation["units"]): boolean {
  if (units === "probability_points") return Math.abs(value * 100) < 0.05;
  if (units === "log_odds") return Math.abs(value) < 0.0005;
  return Math.abs(value) < 0.005;
}

function ContributionRow({
  contribution,
  maxAbs,
  units,
}: {
  contribution: Contribution;
  maxAbs: number;
  units: Explanation["units"];
}) {
  const widthPct = maxAbs > 0 ? (Math.abs(contribution.contribution) / maxAbs) * 100 : 0;
  const isUp = contribution.direction === "up";

  return (
    <div className="flex items-center gap-3 py-1.5">
      <div className="w-40 shrink-0 text-right text-sm text-muted-foreground leading-tight">
        {contribution.display_label}
      </div>
      <div className="flex-1 flex items-center gap-1 min-w-0">
        {/* negative side */}
        <div className="flex-1 flex justify-end">
          {!isUp && (
            <div
              className="h-5 rounded-sm bg-negative/80"
              style={{ width: `${widthPct}%` }}
              aria-hidden="true"
            />
          )}
        </div>
        {/* center line */}
        <div className="w-px h-5 bg-border shrink-0" />
        {/* positive side */}
        <div className="flex-1">
          {isUp && (
            <div
              className="h-5 rounded-sm bg-positive/80"
              style={{ width: `${widthPct}%` }}
              aria-hidden="true"
            />
          )}
        </div>
      </div>
      <div
        className={`w-16 shrink-0 text-sm font-mono ${isUp ? "text-positive" : "text-negative"}`}
      >
        {formatContribution(contribution.contribution, units)}
      </div>
      <div className="w-20 shrink-0 text-xs text-muted-foreground truncate">
        {contribution.formatted_value}
      </div>
    </div>
  );
}

interface Props {
  explanation: Explanation;
  onRequestFull?: () => void;
  fullLoading?: boolean;
}

export function PredictionExplainer({
  explanation,
  onRequestFull,
  fullLoading,
}: Props) {
  const [expanded, setExpanded] = useState(false);

  const units = explanation.units;

  // Drivers with no meaningful effect (e.g. neither team on a back-to-back) round to 0.0% and
  // are pure clutter — drop them from the list and just note how many there were.
  const meaningful = explanation.contributions.filter(
    (c) => !isNegligible(c.contribution, units),
  );
  const negligibleCount = explanation.contributions.length - meaningful.length;

  const visible = expanded ? meaningful : meaningful.slice(0, TOP_N);
  const maxAbs =
    visible.length > 0 ? Math.max(...visible.map((c) => Math.abs(c.contribution))) : 0;

  // There may be more drivers to load: either we're already showing a truncated set, or the
  // parent can fetch the full explanation on demand.
  const canExpand = !expanded && (meaningful.length > TOP_N || onRequestFull != null);

  function handleExpand() {
    setExpanded(true);
    onRequestFull?.();
  }

  return (
    <section
      aria-label="Prediction explanation"
      className="rounded-xl border border-border bg-card/60 p-4 space-y-4"
    >
      {/* Header row */}
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-foreground">
          Win probability drivers
        </h3>
      </div>

      {/* Baseline */}
      <div className="flex justify-between items-baseline text-sm border-b border-border pb-3">
        <span className="text-muted-foreground">
          League-average starting point (50/50)
        </span>
        <span className="font-mono text-muted-foreground">
          {formatUnits(explanation.baseline, units)}
        </span>
      </div>

      {/* Contributions */}
      <div role="list" aria-label="Feature contributions" className="space-y-0.5">
        {visible.map((c) => (
          <div key={c.feature} role="listitem">
            <ContributionRow contribution={c} maxAbs={maxAbs} units={units} />
          </div>
        ))}
      </div>

      {/* Expand / collapse */}
      {canExpand && (
        <button
          onClick={handleExpand}
          disabled={fullLoading}
          className="text-xs text-brand hover:text-brand/80 underline underline-offset-2 transition-colors disabled:opacity-50"
        >
          {fullLoading ? "Loading…" : "See all drivers"}
        </button>
      )}
      {expanded && meaningful.length > TOP_N && (
        <button
          onClick={() => setExpanded(false)}
          className="text-xs text-brand hover:text-brand/80 underline underline-offset-2 transition-colors"
        >
          Show fewer
        </button>
      )}
      {expanded && negligibleCount > 0 && (
        <p className="text-xs text-muted-foreground/70">
          {negligibleCount} other factor{negligibleCount === 1 ? "" : "s"} had no
          meaningful effect on this prediction.
        </p>
      )}

      {/* Final prediction */}
      <div className="flex justify-between text-sm border-t border-border pt-3">
        <span className="text-foreground font-medium">Home win probability</span>
        <span className="font-mono font-semibold text-foreground">
          {formatUnits(explanation.prediction, units)}
        </span>
      </div>

      {/* Honesty caveat */}
      <p className="text-xs text-muted-foreground/80 leading-relaxed">
        {explanation.notes}{" "}
        <span className="italic">
          SHAP explains the model&apos;s reasoning, not causation.
        </span>
      </p>
    </section>
  );
}
