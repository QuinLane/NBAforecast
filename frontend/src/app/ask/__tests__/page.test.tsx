import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiClient, type components } from "@/lib/api-client";
import AskPage from "../page";

vi.mock("@/lib/api-client/client", () => ({
  apiClient: { GET: vi.fn(), POST: vi.fn() },
}));

type AskResponse = components["schemas"]["AskResponse"];

const mockPOST = vi.mocked(apiClient.POST);

function reply(response: Partial<AskResponse> & Pick<AskResponse, "status">) {
  mockPOST.mockResolvedValueOnce({
    data: { columns: [], rows: [], truncated: false, options: [], ...response },
    response: new Response(),
  });
}

const ANSWERED = {
  status: "answered",
  sentence: "Ann averaged the most points per game: 33.5.",
  columns: ["player", "points_per_game"],
  rows: [
    ["Ann", 33.5],
    ["Bo", 26],
  ],
  sql: "SELECT 1",
} satisfies Partial<AskResponse>;

async function askQuestion(text = "Who averaged the most points?") {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <AskPage />
    </QueryClientProvider>,
  );
  await userEvent.type(screen.getByLabelText("Your question"), `${text}{Enter}`);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("AskPage", () => {
  it("shows the sentence, the table and the query on request", async () => {
    reply(ANSWERED);
    await askQuestion();

    expect(await screen.findByText(ANSWERED.sentence)).toBeInTheDocument();
    expect(mockPOST).toHaveBeenCalledWith("/api/v1/ask", {
      body: { question: "Who averaged the most points?" },
    });
    const table = screen.getByRole("table");
    expect(within(table).getByText("points per game")).toBeInTheDocument();
    expect(within(table).getByText("26.0")).toBeInTheDocument();

    expect(screen.queryByText("SELECT 1")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show query" }));
    expect(screen.getByText("SELECT 1")).toBeInTheDocument();
  });

  it("leaves out the table for a single row", async () => {
    reply({ ...ANSWERED, rows: [["Ann", 33.5]] });
    await askQuestion();
    await screen.findByText(ANSWERED.sentence);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says when rows were cut off", async () => {
    reply({ ...ANSWERED, truncated: true });
    await askQuestion();
    expect(await screen.findByText(/Only the first 2 rows are shown/)).toBeInTheDocument();
  });

  it("gives the reason for a refusal", async () => {
    reply({ status: "refused", reason: "Salaries aren't in the data." });
    await askQuestion();
    expect(await screen.findByText("Salaries aren't in the data.")).toBeInTheDocument();
  });

  it("asks the option picked from a clarification", async () => {
    reply({
      status: "clarify",
      clarifying_question: "Which Williams?",
      options: ["How many points did Jalen Williams average?"],
    });
    await askQuestion("How many points did Williams average?");
    await screen.findByText("Which Williams?");

    reply(ANSWERED);
    await userEvent.click(screen.getByRole("button", { name: /Jalen Williams/ }));
    // The clicked button is gone, so focus moves to the question it asked.
    expect(screen.getByText("How many points did Jalen Williams average?")).toHaveFocus();
    expect(await screen.findByText(ANSWERED.sentence)).toBeInTheDocument();
    expect(mockPOST).toHaveBeenLastCalledWith("/api/v1/ask", {
      body: { question: "How many points did Jalen Williams average?" },
    });
  });

  it("asks an example when it is clicked, and shows progress", async () => {
    mockPOST.mockReturnValueOnce(new Promise(() => {}));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <AskPage />
      </QueryClientProvider>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Which team had the worst record?" }));
    expect(await screen.findByText("Working it out…")).toBeInTheDocument();
    expect(screen.getByLabelText("Your question")).toHaveValue("Which team had the worst record?");
  });

  it("shows the question above its answer, even while another is typed", async () => {
    reply(ANSWERED);
    await askQuestion("Who scored most?");
    await screen.findByText(ANSWERED.sentence);
    await userEvent.type(screen.getByLabelText("Your question"), " And next?");
    expect(screen.getByText("Who scored most?")).toBeInTheDocument();
  });

  it("announces the sentence but not the table", async () => {
    reply(ANSWERED);
    await askQuestion();
    const sentence = await screen.findByText(ANSWERED.sentence);
    expect(sentence.closest("[aria-live]")).not.toBeNull();
    expect(screen.getByRole("table").closest("[aria-live]")).toBeNull();
  });

  it("says when the ask page is not set up", async () => {
    mockPOST.mockResolvedValueOnce({
      error: { error: "HTTPException", detail: "NBAF_ASK_POSTGRES_URL is not set" },
      response: new Response(null, { status: 503 }),
    });
    await askQuestion();
    expect(await screen.findByText(/isn't available right now/)).toBeInTheDocument();
  });

  it("shows an error when the request fails", async () => {
    mockPOST.mockResolvedValueOnce({
      error: { error: "HTTPException", detail: "broken" },
      response: new Response(null, { status: 500 }),
    });
    await askQuestion();
    expect(await screen.findByText(/Something went wrong/)).toBeInTheDocument();
  });
});
