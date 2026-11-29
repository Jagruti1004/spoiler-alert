import { describe, expect, it } from "vitest";
import { clockOffsetMs, eventTrail, filtersLabel, fmtPoints, pointsRemaining, remainingMs, shareLine } from "@/lib/format";
import { addSeen, loadSeen, loadSession, MAX_SEEN, saveSession } from "@/lib/storage";

describe("score display", () => {
  it("formats points without trailing .0", () => {
    expect(fmtPoints(10)).toBe("10");
    expect(fmtPoints(9.5)).toBe("9.5");
    expect(fmtPoints(0)).toBe("0");
  });

  it("points remaining mirrors the backend rules", () => {
    expect(pointsRemaining([])).toBe(10);
    expect(pointsRemaining(["skip"])).toBe(9.5);
    expect(pointsRemaining(["wrong"])).toBe(9);
    expect(pointsRemaining(["timeout", "skip", "wrong"])).toBe(8);
    expect(pointsRemaining(Array(12).fill("wrong"))).toBe(0); // never below zero
  });

  it("share line and emoji trail", () => {
    expect(eventTrail(["skip", "wrong", "timeout", "correct"])).toBe("⏭️❌⏰✅");
    expect(shareLine(["skip", "wrong", "correct"], 8.5)).toBe("🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts");
    expect(shareLine(Array(10).fill("skip"), 0)).toMatch(/stumped after 10 clues .* · 0 pts$/);
  });

  it("filters label", () => {
    expect(filtersLabel({ decades: ["1990s", "2000s"], language: "both" })).toBe("1990s · 2000s · Hindi + English");
  });
});

describe("timer math (display only, server is authoritative)", () => {
  const deadline = "2026-11-29T12:00:30.000Z";
  const t0 = Date.parse("2026-11-29T12:00:00.000Z");

  it("counts down to the server deadline", () => {
    expect(remainingMs(deadline, 0, t0)).toBe(30_000);
    expect(remainingMs(deadline, 0, t0 + 31_000)).toBe(0); // never negative
    expect(remainingMs(null, 0, t0)).toBe(0);
  });

  it("corrects for a browser clock that is wrong", () => {
    // browser is 5 s behind the server
    const offset = clockOffsetMs("2026-11-29T12:00:05.000Z", t0);
    expect(offset).toBe(5_000);
    expect(remainingMs(deadline, offset, t0)).toBe(25_000);
  });
});

function memoryStore() {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
}

describe("sessionStorage seen list", () => {
  it("adds ids newest-last without duplicates and caps the length", () => {
    const s = memoryStore();
    addSeen(1, s);
    addSeen(2, s);
    addSeen(1, s);
    expect(loadSeen(s)).toEqual([2, 1]);
    for (let i = 0; i < MAX_SEEN + 10; i++) addSeen(1000 + i, s);
    expect(loadSeen(s)).toHaveLength(MAX_SEEN);
  });

  it("survives corrupt or blocked storage", () => {
    const bad = { getItem: () => "{not json", setItem: () => {} };
    expect(loadSeen(bad)).toEqual([]);
    const throwing = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    expect(loadSeen(throwing)).toEqual([]);
    expect(() => addSeen(1, throwing)).not.toThrow();
    expect(loadSession(null)).toEqual({ rounds: 0, points: 0, counted: [] });
  });

  it("session totals round-trip", () => {
    const s = memoryStore();
    saveSession({ rounds: 2, points: 17.5, counted: ["a", "b"] }, s);
    expect(loadSession(s)).toEqual({ rounds: 2, points: 17.5, counted: ["a", "b"] });
  });
});
