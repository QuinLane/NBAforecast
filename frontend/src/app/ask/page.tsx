"use client";

import { useRef, useState } from "react";
import { AskDetails, AskMessage } from "@/components/ask-answer";
import { Button } from "@/components/ui/button";
import { AskUnavailableError, useAsk } from "@/lib/hooks";

// Only questions that have a saved response, until the AI model is connected.
const EXAMPLES = [
  "Who averaged the most points?",
  "Which team had the worst record?",
  "How did Anthony Edwards do against the Nuggets?",
  "Who made the most clutch free throws?",
  "Who did Cade Cunningham assist the most?",
  "How many points per game did Bridges average?",
];

export default function AskPage() {
  const [question, setQuestion] = useState("");
  const { mutate, data, variables: asked, isPending, error } = useAsk();
  const askedRef = useRef<HTMLParagraphElement>(null);

  function ask(text: string) {
    setQuestion(text);
    mutate(text);
  }

  // The option that was clicked disappears, so keyboard focus moves to the question it asked.
  function askOption(text: string) {
    ask(text);
    askedRef.current?.focus();
  }

  return (
    <main className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-bold tracking-tight">Ask</h1>
        <p className="text-sm text-zinc-500">
          Ask about the 2025-26 season in plain English. Answers cover the regular season unless you
          say otherwise.
        </p>
      </div>

      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          ask(question.trim());
        }}
      >
        <input
          type="text"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          maxLength={300}
          placeholder="Who averaged the most points?"
          aria-label="Your question"
          className="min-w-0 flex-1 rounded-md border border-border bg-background/60 px-3 py-1.5 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-brand/60"
        />
        <Button type="submit" size="lg" disabled={isPending || question.trim() === ""}>
          Ask
        </Button>
      </form>

      <div className="flex flex-wrap gap-2" role="group" aria-label="Example questions">
        {EXAMPLES.map((example) => (
          <Button
            key={example}
            variant="outline"
            size="sm"
            disabled={isPending}
            onClick={() => ask(example)}
          >
            {example}
          </Button>
        ))}
      </div>

      {asked && (
        <p ref={askedRef} tabIndex={-1} className="text-sm text-zinc-400 focus:outline-none">
          {asked}
        </p>
      )}

      {/* Only this part is read out: a whole table would be too much. */}
      <div aria-live="polite" aria-busy={isPending}>
        {isPending && (
          <div className="space-y-2">
            <p className="text-sm text-zinc-500">Working it out…</p>
            <div className="h-11 rounded-lg bg-zinc-800/50 animate-pulse" />
          </div>
        )}
        {error && (
          <p className="text-zinc-400">
            {error instanceof AskUnavailableError
              ? "Ask isn't available right now: its database login isn't set up or can't connect."
              : "Something went wrong and the question wasn't answered."}
          </p>
        )}
        {data && <AskMessage answer={data} />}
      </div>
      {data && <AskDetails answer={data} onAsk={askOption} />}
    </main>
  );
}
