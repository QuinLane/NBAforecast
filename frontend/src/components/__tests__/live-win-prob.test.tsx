import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LiveWinProb } from "../live-win-prob";
import type { LiveGameState } from "@/lib/hooks";

class FakeEventSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static all: FakeEventSource[] = [];
  readyState = FakeEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;

  constructor(readonly url: string) {
    FakeEventSource.all.push(this);
  }
  close() {
    this.readyState = FakeEventSource.CLOSED;
  }
  send(state: LiveGameState) {
    act(() => {
      this.readyState = FakeEventSource.OPEN;
      this.onopen?.();
      this.onmessage?.({ data: JSON.stringify(state) });
    });
  }
  fail(readyState: number) {
    act(() => {
      this.readyState = readyState;
      this.onerror?.();
    });
  }
}

function makeState(homeScore: number, overrides?: Partial<LiveGameState>): LiveGameState {
  return {
    game_id: "g1",
    mode: "live",
    status: "live",
    status_text: "Q4 2:10",
    start_time: null,
    home_team: { team_id: 1, abbreviation: "BOS", full_name: "Boston Celtics" },
    away_team: { team_id: 2, abbreviation: "LAL", full_name: "Los Angeles Lakers" },
    point: {
      event_num: homeScore,
      period: 4,
      clock: "2:10",
      seconds_remaining: 130,
      home_score: homeScore,
      away_score: 99,
      home_win_prob: 0.71,
      description: "Tatum makes a layup",
      drivers: [{ label: "Score margin", value: "+2", contribution: 0.2, direction: "up" }],
    },
    seen_at: "2025-10-22T01:58:03Z",
    version: homeScore,
    stale: false,
    ...overrides,
  };
}

const latest = () => FakeEventSource.all[FakeEventSource.all.length - 1];

beforeEach(() => {
  FakeEventSource.all = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("LiveWinProb", () => {
  it("shows each update as the server pushes it", () => {
    render(<LiveWinProb gameId="g1" />);
    expect(latest().url).toContain("/api/v1/live/games/g1/stream");

    latest().send(makeState(101));
    expect(screen.getByText("101–99")).toBeInTheDocument();
    expect(screen.getByText("71.0%")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Live");

    latest().send(makeState(103));
    expect(screen.getByText("103–99")).toBeInTheDocument();
  });

  it("ignores an update older than the one on screen", () => {
    render(<LiveWinProb gameId="g1" />);
    latest().send(makeState(103));
    latest().send(makeState(101));
    expect(screen.getByText("103–99")).toBeInTheDocument();
  });

  it("says when updates are paused, and when they resume", () => {
    render(<LiveWinProb gameId="g1" />);
    latest().send(makeState(101));
    latest().send(makeState(101, { stale: true }));
    expect(screen.getByRole("status")).toHaveTextContent("Updates paused");
    latest().send(makeState(101));
    expect(screen.getByRole("status")).toHaveTextContent("Live");
  });

  it("labels a replay", () => {
    render(<LiveWinProb gameId="g1" />);
    latest().send(makeState(101, { mode: "replay" }));
    expect(screen.getByText("Replay of a finished game")).toBeInTheDocument();
  });

  it("closes the stream on the final instead of reconnecting forever", () => {
    render(<LiveWinProb gameId="g1" />);
    latest().send(makeState(110, { status: "final" }));
    expect(screen.getByRole("status")).toHaveTextContent("Final");
    expect(latest().readyState).toBe(FakeEventSource.CLOSED);
  });

  it("keeps the last numbers while the browser reconnects", () => {
    render(<LiveWinProb gameId="g1" />);
    latest().send(makeState(101));
    latest().fail(FakeEventSource.CONNECTING);
    expect(screen.getByRole("status")).toHaveTextContent("Reconnecting…");
    expect(screen.getByText("101–99")).toBeInTheDocument();
    expect(FakeEventSource.all).toHaveLength(1);
  });

  it("tries again itself after an error response", () => {
    vi.useFakeTimers();
    render(<LiveWinProb gameId="g1" />);
    latest().fail(FakeEventSource.CLOSED);
    expect(screen.getByText(/No live data/)).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(5_000));
    expect(FakeEventSource.all).toHaveLength(2);
    latest().send(makeState(101));
    expect(screen.getByText("101–99")).toBeInTheDocument();
  });

  it("closes the stream when the page is left", () => {
    const { unmount } = render(<LiveWinProb gameId="g1" />);
    unmount();
    expect(latest().readyState).toBe(FakeEventSource.CLOSED);
  });
});
