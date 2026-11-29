// Browser storage, always wrapped in try/catch: private windows and blocked storage must
// never break the game, they just lose the convenience.
//
//   localStorage    device token (anonymous player id), last filters
//   sessionStorage  movies already seen this session (sent to the server as excludes,
//                   DECISIONS_LOG D19) and the session score total

import type { Filters } from "./types";

const KEYS = {
  token: "spoiler-alert:token",
  filters: "spoiler-alert:filters",
  seen: "spoiler-alert:seen",
  session: "spoiler-alert:session",
};

export const MAX_SEEN = 500; // same cap as the backend's max_client_excludes

type StoreLike = Pick<Storage, "getItem" | "setItem">;

function store(kind: "local" | "session"): StoreLike | null {
  try {
    return typeof window === "undefined" ? null : kind === "local" ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

function read<T>(s: StoreLike | null, key: string, fallback: T): T {
  try {
    const raw = s?.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(s: StoreLike | null, key: string, value: unknown): void {
  try {
    s?.setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or blocked: ignore */
  }
}

let memoryToken: string | null = null;

function randomToken(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

/** Random anonymous device id. Falls back to an in-memory token if storage is blocked. */
export function getDeviceToken(s: StoreLike | null = store("local")): string {
  const existing = read<string | null>(s, KEYS.token, null);
  if (existing) return existing;
  memoryToken ??= randomToken();
  write(s, KEYS.token, memoryToken);
  return memoryToken;
}

export function loadFilters(s: StoreLike | null = store("local")): Filters | null {
  return read<Filters | null>(s, KEYS.filters, null);
}

export function saveFilters(f: Filters, s: StoreLike | null = store("local")): void {
  write(s, KEYS.filters, f);
}

export function loadSeen(s: StoreLike | null = store("session")): number[] {
  const v = read<unknown>(s, KEYS.seen, []);
  return Array.isArray(v) ? v.filter((x): x is number => Number.isInteger(x)) : [];
}

/** Add a movie to this session's "already seen" list (newest last, capped, no duplicates). */
export function addSeen(tmdbId: number, s: StoreLike | null = store("session")): number[] {
  const next = [...loadSeen(s).filter((id) => id !== tmdbId), tmdbId].slice(-MAX_SEEN);
  write(s, KEYS.seen, next);
  return next;
}

export interface SessionTotals {
  rounds: number;
  points: number;
  counted: string[]; // round ids already added, so a re-render can't double count
}

export function loadSession(s: StoreLike | null = store("session")): SessionTotals {
  return read<SessionTotals>(s, KEYS.session, { rounds: 0, points: 0, counted: [] });
}

export function saveSession(t: SessionTotals, s: StoreLike | null = store("session")): void {
  write(s, KEYS.session, { ...t, counted: t.counted.slice(-50) });
}
