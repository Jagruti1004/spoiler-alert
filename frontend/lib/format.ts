// Pure display helpers (unit-tested in tests/format.test.ts).

import type { EventKind, Filters, RoundView } from "./types";

export const START_POINTS = 10;
const PENALTY: Record<Exclude<EventKind, "correct">, number> = { wrong: 1, skip: 0.5, timeout: 0.5 };
const EMOJI: Record<EventKind, string> = { wrong: "❌", skip: "⏭️", timeout: "⏰", correct: "✅" };

/** 9.5 -> "9.5", 9 -> "9", 0 -> "0" */
export function fmtPoints(n: number): string {
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

/** Points a correct guess would score right now (mirrors backend scoring.apply). */
export function pointsRemaining(events: EventKind[]): number {
  let score = START_POINTS;
  for (const e of events) if (e !== "correct") score = Math.max(0, score - PENALTY[e]);
  return Math.round(score * 10) / 10;
}

export function eventTrail(events: EventKind[]): string {
  return events.map((e) => EMOJI[e]).join("");
}

/** Client-side copy of the share line, used if the result payload is missing it. */
export function shareLine(events: EventKind[], finalScore: number): string {
  const trail = eventTrail(events);
  if (events.at(-1) === "correct") {
    return `🎬 Spoiler Alert — got it on clue ${events.length} ${trail} · ${fmtPoints(finalScore)} pts`;
  }
  return `🎬 Spoiler Alert — stumped after 10 clues ${trail} · 0 pts`;
}

/** Server clock minus browser clock, measured when a response arrives. */
export function clockOffsetMs(serverNowIso: string, receivedAtMs: number): number {
  return Date.parse(serverNowIso) - receivedAtMs;
}

/** Milliseconds left on the current clue, from the server's deadline (never negative). */
export function remainingMs(deadlineIso: string | null, offsetMs: number, nowMs: number): number {
  if (!deadlineIso) return 0;
  return Math.max(0, Date.parse(deadlineIso) - (nowMs + offsetMs));
}

export function filtersLabel(f: Filters): string {
  const lang = { hi: "Hindi", en: "English", both: "Hindi + English" }[f.language];
  return `${f.decades.join(" · ")} · ${lang}`;
}

export function isFinished(r: RoundView | null): boolean {
  return !!r && r.state !== "active";
}
