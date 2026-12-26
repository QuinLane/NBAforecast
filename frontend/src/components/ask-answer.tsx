"use client";

import { useState } from "react";
import type { components } from "@/lib/api-client";

type AskResponse = components["schemas"]["AskResponse"];
type Cell = AskResponse["rows"][number][number];

interface AskAnswerProps {
  answer: AskResponse;
  onAsk: (question: string) => void;
}

/** Decimal places to show for a column, so 26 lines up as 26.0 next to 33.5. */
function decimalPlaces(cells: Cell[]): number {
  return Math.max(
    0,
    ...cells.map((cell) =>
      typeof cell === "number" ? (String(cell).split(".")[1]?.length ?? 0) : 0,
    ),
  );
}

function formatCell(cell: Cell, places: number): string {
  if (cell === null) return "—";
  return typeof cell === "number" ? cell.toFixed(places) : String(cell);
}

function ResultTable({ columns, rows }: Pick<AskResponse, "columns" | "rows">) {
  const formats = columns.map((_, i) => {
    const cells = rows.map((row) => row[i]);
    return {
      places: decimalPlaces(cells),
      align: cells.some((cell) => typeof cell === "number")
        ? "text-right font-mono tabular-nums"
        : "text-left",
    };
  });

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-zinc-500 border-b border-zinc-800">
            {columns.map((column, i) => (
              <th
                key={i}
                className={`py-2 px-2 font-medium first-letter:uppercase ${formats[i].align}`}
              >
                {column.replaceAll("_", " ")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r} className="border-b border-zinc-900 hover:bg-zinc-900/50">
              {row.map((cell, i) => (
                <td key={i} className={`py-2 px-2 ${formats[i].align}`}>
                  {formatCell(cell, formats[i].places)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function TableAndQuery({ answer }: Pick<AskAnswerProps, "answer">) {
  const [showQuery, setShowQuery] = useState(false);

  return (
    <div className="space-y-4">
      {answer.rows.length > 1 && <ResultTable columns={answer.columns} rows={answer.rows} />}
      {answer.truncated && (
        <p className="text-xs text-zinc-500">
          Only the first {answer.rows.length} rows are shown. There are more.
        </p>
      )}

      <div className="space-y-2">
        <button
          onClick={() => setShowQuery((shown) => !shown)}
          aria-expanded={showQuery}
          className="text-sm text-zinc-400 hover:text-zinc-200 transition-colors"
        >
          {showQuery ? "Hide query" : "Show query"}
        </button>
        {showQuery && (
          <pre className="overflow-x-auto rounded-lg border border-border bg-card p-4 font-mono text-xs">
            {answer.sql}
          </pre>
        )}
      </div>
    </div>
  );
}

/** The answer itself: a sentence, the reason there isn't one, or a question back. */
export function AskMessage({ answer }: Pick<AskAnswerProps, "answer">) {
  switch (answer.status) {
    case "answered":
      return <p className="text-lg font-semibold">{answer.sentence}</p>;
    case "refused":
      return (
        <div className="space-y-1">
          <p className="font-semibold">I can&apos;t answer that.</p>
          <p className="text-sm text-zinc-400">{answer.reason}</p>
        </div>
      );
    case "clarify":
      return <p className="font-semibold">{answer.clarifying_question}</p>;
  }
}

/** What goes under the message: the table and query, or the questions to pick from. */
export function AskDetails({ answer, onAsk }: AskAnswerProps) {
  switch (answer.status) {
    case "answered":
      return <TableAndQuery answer={answer} />;
    case "refused":
      return null;
    case "clarify":
      return (
        <div className="flex flex-col items-start gap-1">
          {answer.options.map((option) => (
            <button
              key={option}
              onClick={() => onAsk(option)}
              className="text-sm text-zinc-400 hover:text-zinc-200 transition-colors"
            >
              {option}
            </button>
          ))}
        </div>
      );
  }
}
