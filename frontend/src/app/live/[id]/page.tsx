"use client";

import Link from "next/link";
import { use } from "react";
import { LiveWinProb } from "@/components/live-win-prob";

export default function LiveGamePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <main className="max-w-2xl mx-auto px-4 py-8 space-y-6">
      <Link href="/live" className="text-sm text-zinc-500 hover:text-zinc-300 transition-colors">
        ← All live games
      </Link>
      <LiveWinProb key={id} gameId={id} />
    </main>
  );
}
