export type Mode = "live" | "replay";

export interface Status {
  live_model: string | null;
  max_tool_calls: number;
  replays: { id: string; title: string; recorded: { model: string; date: string }; prompts: string[] }[];
}

export interface RecipeSummary {
  recipe_id: string;
  name: string;
  minutes: number;
  kcal_per_serving: number;
  protein_g: number;
  ingredients: string[];
}

export interface RecipeDetails extends Omit<RecipeSummary, "ingredients"> {
  ingredients: Record<string, string>;
  staples: Record<string, string>;
  steps: string[];
  provenance: { source: string; dataset: string; method: string };
}

export interface PlanItem {
  day: number;
  meal: string;
  servings: number;
  recipe_id: string;
  recipe_name: string;
  kcal_per_serving: number;
}

export interface Proposal {
  id: string;
  items: PlanItem[];
  expires_at: number;
}

export interface ToolEvent {
  type: "tool";
  call_id: string;
  name: string;
  status: "ok" | "rejected" | "failed";
  arguments: Record<string, unknown> | string;
  result: Record<string, unknown>;
  elapsed_ms: number;
}

export type AgentEvent =
  | { type: "start"; conversation_id: string; mode: Mode }
  | { type: "model"; elapsed_ms: number; emitted: string[] }
  | ToolEvent
  | { type: "proposal"; proposal: Proposal }
  | { type: "reply"; text: string; ungrounded: string[] }
  | { type: "error"; message: string };

async function request(url: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(url, init).catch(() => {
    throw new Error("The NutriTrack backend is not responding.");
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(typeof body?.detail === "string" ? body.detail : `Request failed (HTTP ${response.status}).`);
  }
  return response;
}

export const getStatus = async (): Promise<Status> => (await request("/api/status")).json();
export const getPlan = async (): Promise<PlanItem[]> => (await request("/api/plan")).json();
export const approve = async (id: string): Promise<PlanItem[]> =>
  (await request(`/api/proposals/${id}/approve`, { method: "POST" })).json();

/** Send one message and yield the agent's events as the backend produces them. */
export async function* chat(mode: Mode, message: string, conversationId: string | null): AsyncGenerator<AgentEvent> {
  const response = await request("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ mode, message, conversation_id: conversationId }),
  });
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop()!;
    for (const line of lines) yield JSON.parse(line);
  }
}
