import { describe, expect, it, vi } from "vitest";
import { ApiError, type Api } from "@/lib/api";
import { createGameStore } from "@/lib/store";
import type { ActionResult, EventKind, ResultView, RoundView } from "@/lib/types";

const NOW = Date.parse("2026-11-29T12:00:00Z");

function round(clue: number, events: EventKind[] = [], state: RoundView["state"] = "active", score = 10): RoundView {
  return {
    id: "r1",
    state,
    clue_number: clue,
    clues: Array.from({ length: clue }, (_, i) => `clue ${i + 1}`),
    score,
    events,
    timer: { deadline: new Date(NOW + 30_000).toISOString(), server_now: new Date(NOW + 2_000).toISOString(), seconds_per_clue: 30 },
  };
}

function result(r: RoundView): ResultView {
  return {
    round: r,
    answer: { tmdb_id: 42, title: "The Keeper of Storms", year: 2011, poster: null },
    clues: [],
    share_line: "🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts",
    source: { title: "T", url: "https://en.wikipedia.org/wiki/T", license: "CC BY-SA 4.0" },
  };
}

function fakeStorage() {
  let seen: number[] = [];
  let session = { rounds: 0, points: 0, counted: [] as string[] };
  return {
    loadSeen: () => seen,
    addSeen: (id: number) => (seen = [...seen, id]),
    loadSession: () => session,
    saveSession: (s: typeof session) => (session = s),
    saveFilters: vi.fn(),
    loadFilters: () => null,
    get seen() {
      return seen;
    },
  };
}

function setup(overrides: Partial<Api> = {}) {
  const api: Api = {
    health: vi.fn(async () => {}),
    createRound: vi.fn(async () => round(1)),
    getRound: vi.fn(async () => round(1)),
    guess: vi.fn(async () => ({ round: round(2, ["wrong"], "active", 9), correct: false })),
    skip: vi.fn(async () => ({ round: round(2, ["skip"], "active", 9.5), correct: null })),
    result: vi.fn(async (id: string) => result({ ...round(3, ["skip", "wrong", "correct"], "won", 8.5), id })),
    search: vi.fn(async () => ({ results: [], page: 1, has_more: false })),
    posters: vi.fn(async () => []),
    stats: vi.fn(),
    ...overrides,
  } as Api;
  const storage = fakeStorage();
  const store = createGameStore({ api, now: () => NOW, revealMs: 0, storage });
  return { api, store, storage };
}

const movie = (id: number) => ({ tmdb_id: id, title: `Movie ${id}`, year: 2010, poster: null });

describe("game store", () => {
  it("start: setup -> loading -> playing, sends seen ids, measures clock offset", async () => {
    const { api, store, storage } = setup();
    storage.addSeen(7);
    const p = store.getState().start();
    expect(store.getState().phase).toBe("loading");
    await p;
    expect(api.createRound).toHaveBeenCalledWith({ decades: ["2000s", "2010s"], language: "both" }, [7]);
    expect(store.getState().phase).toBe("playing");
    expect(store.getState().round?.clue_number).toBe(1);
    expect(store.getState().offsetMs).toBe(2_000); // server clock 2 s ahead
  });

  it("does not start without a decade", async () => {
    const { api, store } = setup();
    store.getState().setFilters({ decades: [], language: "en" });
    await store.getState().start();
    expect(api.createRound).not.toHaveBeenCalled();
    expect(store.getState().phase).toBe("setup");
  });

  it("wrong guess sends the current clue number and shows the next clue", async () => {
    const { api, store } = setup();
    await store.getState().start();
    await store.getState().guess(movie(5));
    expect(api.guess).toHaveBeenCalledWith("r1", 5, 1);
    const s = store.getState();
    expect(s.round?.clue_number).toBe(2);
    expect(s.round?.score).toBe(9);
    expect(s.feedback).toMatchObject({ kind: "wrong", guess: "Movie 5" });
    expect(s.pending).toBe(false);
  });

  it("skip shows the next clue", async () => {
    const { store } = setup();
    await store.getState().start();
    await store.getState().skip();
    expect(store.getState().round?.clue_number).toBe(2);
    expect(store.getState().feedback?.kind).toBe("skip");
  });

  it("correct guess -> result, remembers the movie in sessionStorage, adds to session total once", async () => {
    const { store, storage } = setup({
      guess: vi.fn(async () => ({ round: round(3, ["skip", "wrong", "correct"], "won", 8.5), correct: true })),
    });
    await store.getState().start();
    await store.getState().guess(movie(42));
    const s = store.getState();
    expect(s.phase).toBe("result");
    expect(s.result?.answer.title).toBe("The Keeper of Storms");
    expect(storage.seen).toEqual([42]);
    expect(s.session).toMatchObject({ rounds: 1, points: 8.5 });
  });

  it("ignores clicks while a request is pending (no double actions)", async () => {
    let release!: () => void;
    const { api, store } = setup({
      skip: vi.fn(() => new Promise<ActionResult>((r) => (release = () => r({ round: round(2, ["skip"]), correct: null })))),
    });
    await store.getState().start();
    const first = store.getState().skip();
    await store.getState().skip();
    await store.getState().guess(movie(1));
    release();
    await first;
    expect(api.skip).toHaveBeenCalledTimes(1);
    expect(api.guess).not.toHaveBeenCalled();
  });

  it("time up: asks the server, which applies the auto-skip", async () => {
    const { api, store } = setup({ getRound: vi.fn(async () => round(2, ["timeout"], "active", 9.5)) });
    await store.getState().start();
    await store.getState().timeUp();
    expect(api.getRound).toHaveBeenCalledWith("r1");
    expect(store.getState().round?.clue_number).toBe(2);
    expect(store.getState().feedback?.kind).toBe("timeout");
  });

  it("time up on clue 10 ends the round and reveals the answer", async () => {
    const lost = round(10, Array(10).fill("timeout"), "lost", 0);
    const { store } = setup({ getRound: vi.fn(async () => lost), result: vi.fn(async () => result(lost)) });
    await store.getState().start();
    await store.getState().timeUp();
    expect(store.getState().phase).toBe("result");
  });

  it("late guess (409 time_up) resyncs and tells the player it was too late", async () => {
    const { store } = setup({
      guess: vi.fn(async () => {
        throw new ApiError(409, "time_up", "late", undefined, 2);
      }),
      getRound: vi.fn(async () => round(2, ["timeout"], "active", 9.5)),
    });
    await store.getState().start();
    await store.getState().guess(movie(42));
    expect(store.getState().round?.clue_number).toBe(2);
    expect(store.getState().feedback?.kind).toBe("late");
    expect(store.getState().phase).toBe("playing");
  });

  it("quota exhausted -> resting screen with the reset time", async () => {
    const { store } = setup({
      createRound: vi.fn(async () => {
        throw new ApiError(503, "clue_writer_resting", "resting", 120);
      }),
    });
    await store.getState().start();
    expect(store.getState().phase).toBe("resting");
    expect(store.getState().restingUntil).toBe(NOW + 120_000);
  });

  it("network failure -> error screen; back to setup resets", async () => {
    const { store } = setup({
      createRound: vi.fn(async () => {
        throw new ApiError(0, "network", "Can't reach the server.");
      }),
    });
    await store.getState().start();
    expect(store.getState()).toMatchObject({ phase: "error", errorMessage: "Can't reach the server." });
    store.getState().backToSetup();
    expect(store.getState().phase).toBe("setup");
  });
});
