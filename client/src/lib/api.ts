import type { AiTurnResponse, ApiError, ModelInfo, ModelsResponse } from "@shared/apiTypes";
import type { GameState } from "@shared/gameEngine";
import type { MatchTelemetry } from "@shared/telemetry";

/**
 * Public base URL of the AI Arena server, e.g. `https://tribal-wars-api.onrender.com` on Vercel
 * (set NEXT_PUBLIC_API_URL; not a secret, API keys stay on the server). Inlined at build time.
 */
export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:4000").replace(/\/$/, "");

/** Client-side cap on one AI turn request (server already caps LLM calls at ~10s). */
const AI_TURN_TIMEOUT_MS = 15_000;

/** Offline bots, used in the lobby when the server is unreachable (they then run in the browser). */
export const LOCAL_BOTS: ModelInfo[] = [
  { id: "offline:heuristic", provider: "offline", model: "", label: "Heuristic Shaman", available: true, description: "Runs in your browser." },
  { id: "offline:random", provider: "offline", model: "", label: "Random Spirit", available: true, description: "Runs in your browser." },
];

/** Model catalog; `refresh` asks the server to re-discover live free models from Groq / OpenRouter. */
export async function fetchModels(signal?: AbortSignal, refresh = false): Promise<ModelsResponse> {
  const res = await fetch(`${API_URL}/api/models${refresh ? "?refresh=true" : ""}`, { signal });
  if (!res.ok) throw new Error(`Server responded ${res.status}`);
  return (await res.json()) as ModelsResponse;
}

export async function requestAiTurn(state: GameState, modelId: string, signal: AbortSignal): Promise<AiTurnResponse> {
  const res = await fetch(`${API_URL}/api/ai-turn`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ state, modelId }),
    signal: AbortSignal.any([signal, AbortSignal.timeout(AI_TURN_TIMEOUT_MS)]),
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiError | null;
    throw new Error(body?.error ?? `Server responded ${res.status}`);
  }
  return (await res.json()) as AiTurnResponse;
}

/**
 * Saves a completed match to the server's research archive (the server re-derives all metrics).
 * `"disabled"`: the server runs with AUTO_SAVE_MATCHES=false and stored nothing.
 */
export async function submitMatch(match: MatchTelemetry, signal?: AbortSignal): Promise<"saved" | "duplicate" | "disabled"> {
  const res = await fetch(`${API_URL}/api/matches`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(match),
    signal: AbortSignal.any([...(signal ? [signal] : []), AbortSignal.timeout(15_000)]),
  });
  if (res.status === 409) return "duplicate";
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiError | null;
    throw new Error(body?.error ?? `Server responded ${res.status}`);
  }
  const body = (await res.json().catch(() => null)) as { saved?: boolean } | null;
  return body?.saved === false ? "disabled" : "saved";
}

/**
 * Size of the server's research archive, or `null` when it is not public (403 in
 * production / ADMIN_API_SECRET set) or the server is unreachable. The browser never
 * holds the admin secret, so the archive is only reachable on an open local server.
 */
export async function fetchArchiveCount(signal?: AbortSignal): Promise<number | null> {
  try {
    const res = await fetch(`${API_URL}/api/matches`, { signal });
    if (!res.ok) return null;
    const body = (await res.json()) as { count?: unknown };
    return typeof body.count === "number" ? body.count : null;
  } catch {
    return null;
  }
}

/** Download URL of the whole archive (`format` json or csv), served as an attachment. */
export function archiveExportUrl(format: "json" | "csv"): string {
  return `${API_URL}/api/matches/export-all?format=${format}`;
}
