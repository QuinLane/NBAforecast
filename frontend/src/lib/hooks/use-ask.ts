import { useMutation } from "@tanstack/react-query";
import { apiClient } from "../api-client/client";

/** The ask page's database login is missing or can't connect. */
export class AskUnavailableError extends Error {}

/** Ask one plain-English question. A refusal is a normal answer, not an error. */
export function useAsk() {
  return useMutation({
    mutationFn: async (question: string) => {
      const { data, error, response } = await apiClient.POST("/api/v1/ask", { body: { question } });
      if (response.status === 503) throw new AskUnavailableError();
      if (error) throw new Error("Failed to ask the question");
      return data;
    },
  });
}
