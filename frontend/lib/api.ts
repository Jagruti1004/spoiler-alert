// Typed client for the backend. Every failure becomes an ApiError with a stable `code`
// (the backend's error.code, or "network" / "timeout"), so the UI switches on codes,
// never on message text.

import type { ActionResult, Filters, ResultView, RoundView, SearchResult, Stats } from "./types";
import { getDeviceToken } from "./storage";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public retryAfterSeconds?: number,
    public currentClue?: number,
  ) {
    super(message);
  }
}

export interface Api {
  health(): Promise<void>;
  createRound(filters: Filters, excludeTmdbIds: number[]): Promise<RoundView>;
  getRound(id: string): Promise<RoundView>;
  guess(id: string, tmdbId: number, clueNumber: number): Promise<ActionResult>;
  skip(id: string, clueNumber: number): Promise<ActionResult>;
  result(id: string): Promise<ResultView>;
  search(q: string, signal?: AbortSignal): Promise<SearchResult[]>;
  posters(language: Filters["language"]): Promise<string[]>;
  stats(): Promise<Stats>;
}

const BASE = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");

async function request<T>(path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<T> {
  const { timeoutMs = 15_000, signal, ...rest } = init;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort("timeout"), timeoutMs);
  signal?.addEventListener("abort", () => ctrl.abort(signal.reason));
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...rest,
      signal: ctrl.signal,
      headers: { "content-type": "application/json", "x-player-token": getDeviceToken(), ...rest.headers },
    });
  } catch (e) {
    if (signal?.aborted) throw e; // the caller cancelled (e.g. a newer search keystroke)
    const timedOut = ctrl.signal.reason === "timeout";
    throw new ApiError(0, timedOut ? "timeout" : "network", timedOut ? "The server took too long." : "Can't reach the server.");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const err = body?.error ?? {};
    throw new ApiError(res.status, err.code ?? "http_error", err.message ?? `HTTP ${res.status}`, err.retry_after_seconds, err.current_clue);
  }
  return res.json() as Promise<T>;
}

const post = (body: unknown) => ({ method: "POST", body: JSON.stringify(body) });

export const api: Api = {
  // Cold start on Render's free tier takes ~1 min, so the warm-up ping gets a long timeout.
  health: () => request("/health", { timeoutMs: 90_000 }),
  // A live round can take a while (Wikipedia + LLM + a possible repair retry).
  createRound: (filters, exclude) =>
    request("/rounds", { ...post({ ...filters, exclude_tmdb_ids: exclude }), timeoutMs: 90_000 }),
  getRound: (id) => request(`/rounds/${id}`),
  guess: (id, tmdbId, clueNumber) => request(`/rounds/${id}/guess`, post({ tmdb_id: tmdbId, clue_number: clueNumber })),
  skip: (id, clueNumber) => request(`/rounds/${id}/skip`, post({ clue_number: clueNumber })),
  result: (id) => request(`/rounds/${id}/result`),
  search: async (q, signal) => (await request<{ results: SearchResult[] }>(`/search?q=${encodeURIComponent(q)}`, { signal })).results,
  posters: async (language) => (await request<{ posters: string[] }>(`/posters?language=${language}`)).posters,
  stats: () => request("/stats"),
};
