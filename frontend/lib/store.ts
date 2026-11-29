// The game as an explicit state machine (Zustand, vanilla store so tests need no React).
//
//   setup ──start──▶ loading ──round──▶ playing ──won/lost──▶ revealing ──▶ result
//     ▲                 │                  │ ▲                                │
//     │                 ├─quota─▶ resting   │ └─ wrong / skip / timeout ──────┘ (stay)
//     │                 └─error─▶ error     │
//     └────────────── backToSetup ◀─────────┴──────── next ─▶ loading
//
// The server is the source of truth for score, clue number and timer. The store only
// mirrors the latest RoundView it received, plus UI-only state (feedback, pending).

import { createStore } from "zustand/vanilla";
import { ApiError, type Api } from "./api";
import { clockOffsetMs } from "./format";
import * as storage from "./storage";
import type { Filters, ResultView, RoundView, SearchResult } from "./types";

export type Phase = "setup" | "loading" | "playing" | "revealing" | "result" | "resting" | "error";
export type FeedbackKind = "wrong" | "skip" | "timeout" | "late" | "correct";

export interface Feedback {
  kind: FeedbackKind;
  seq: number; // increments on every feedback so the same kind twice still re-animates
  guess?: string;
}

export interface GameState {
  phase: Phase;
  filters: Filters;
  round: RoundView | null;
  result: ResultView | null;
  feedback: Feedback | null;
  pending: boolean; // a guess/skip/poll is in flight: disable buttons
  offsetMs: number; // server clock minus browser clock
  restingUntil: number | null; // epoch ms
  errorMessage: string | null;
  session: storage.SessionTotals;

  hydrate(): void;
  setFilters(f: Filters): void;
  start(): Promise<void>;
  guess(movie: SearchResult): Promise<void>;
  skip(): Promise<void>;
  timeUp(): Promise<void>;
  next(): Promise<void>;
  backToSetup(): void;
}

export interface StoreDeps {
  api: Api;
  now?: () => number;
  revealMs?: number;
  storage?: Pick<typeof storage, "loadSeen" | "addSeen" | "loadSession" | "saveSession" | "saveFilters" | "loadFilters">;
}

export const DEFAULT_FILTERS: Filters = { decades: ["2000s", "2010s"], language: "both" };
const REVEAL_MS = 900; // let the "correct!" / final-clue animation play before the result screen

export function createGameStore({ api, now = Date.now, revealMs = REVEAL_MS, storage: st = storage }: StoreDeps) {
  let seq = 0;

  return createStore<GameState>()((set, get) => {
    const feedback = (kind: FeedbackKind, guess?: string): Feedback => ({ kind, seq: ++seq, guess });

    const applyRound = (round: RoundView, receivedAt = now()) =>
      set({ round, offsetMs: clockOffsetMs(round.timer.server_now, receivedAt) });

    const fail = (e: unknown) => {
      if (e instanceof ApiError && e.code === "clue_writer_resting") {
        set({ phase: "resting", pending: false, restingUntil: now() + (e.retryAfterSeconds ?? 600) * 1000 });
        return;
      }
      const message = e instanceof ApiError ? e.message : "Something went wrong.";
      set({ phase: "error", pending: false, errorMessage: message });
    };

    const finish = async (round: RoundView) => {
      set({ phase: "revealing" });
      try {
        const [result] = await Promise.all([api.result(round.id), new Promise((r) => setTimeout(r, revealMs))]);
        st.addSeen(result.answer.tmdb_id);
        const s = get().session;
        const session = s.counted.includes(round.id)
          ? s
          : { rounds: s.rounds + 1, points: Math.round((s.points + result.round.score) * 10) / 10, counted: [...s.counted, round.id] };
        st.saveSession(session);
        set({ phase: "result", result, session, pending: false });
      } catch (e) {
        fail(e);
      }
    };

    // Re-sync with the server after a refused action (late guess, double click).
    const resync = async (kind: FeedbackKind | null) => {
      const id = get().round?.id;
      if (!id) return;
      const round = await api.getRound(id);
      applyRound(round);
      if (kind) set({ feedback: feedback(kind) });
      if (round.state !== "active") await finish(round);
      else set({ pending: false });
    };

    const act = async (run: (r: RoundView) => Promise<{ round: RoundView; correct: boolean | null }>, onMiss: FeedbackKind, guessTitle?: string) => {
      const round = get().round;
      if (!round || get().phase !== "playing" || get().pending) return;
      set({ pending: true });
      try {
        const res = await run(round);
        applyRound(res.round);
        if (res.correct) {
          set({ feedback: feedback("correct", guessTitle) });
          await finish(res.round);
          return;
        }
        set({ feedback: feedback(onMiss, guessTitle) });
        if (res.round.state !== "active") await finish(res.round);
        else set({ pending: false });
      } catch (e) {
        if (e instanceof ApiError && (e.code === "time_up" || e.code === "stale_clue")) {
          await resync(e.code === "time_up" ? "late" : null).catch(fail);
        } else if (e instanceof ApiError && e.code === "round_over") {
          await finish(round);
        } else {
          fail(e);
        }
      }
    };

    return {
      phase: "setup",
      // Defaults first, storage in hydrate(): the static HTML is prerendered without a
      // browser, so reading storage during creation would cause a hydration mismatch.
      filters: DEFAULT_FILTERS,
      round: null,
      result: null,
      feedback: null,
      pending: false,
      offsetMs: 0,
      restingUntil: null,
      errorMessage: null,
      session: { rounds: 0, points: 0, counted: [] },

      hydrate() {
        set({ filters: st.loadFilters() ?? DEFAULT_FILTERS, session: st.loadSession() });
      },

      setFilters(filters) {
        set({ filters });
        st.saveFilters(filters);
      },

      async start() {
        const { filters } = get();
        if (filters.decades.length === 0) return;
        set({ phase: "loading", round: null, result: null, feedback: null, pending: false, errorMessage: null });
        try {
          const sentAt = now();
          const round = await api.createRound(filters, st.loadSeen());
          applyRound(round, Math.max(sentAt, now()));
          set({ phase: "playing" });
        } catch (e) {
          fail(e);
        }
      },

      guess: (movie) => act((r) => api.guess(r.id, movie.tmdb_id, r.clue_number), "wrong", movie.title),

      skip: () => act((r) => api.skip(r.id, r.clue_number), "skip"),

      async timeUp() {
        // The countdown hit zero (+ grace). Ask the server, which applies the auto-skip.
        const round = get().round;
        if (!round || get().phase !== "playing" || get().pending) return;
        set({ pending: true });
        try {
          const fresh = await api.getRound(round.id);
          applyRound(fresh);
          const moved = fresh.clue_number !== round.clue_number || fresh.state !== "active";
          if (moved) set({ feedback: feedback("timeout") });
          if (fresh.state !== "active") await finish(fresh);
          else set({ pending: false });
          // Our clock ran slightly ahead of the server's: the deadline hasn't passed there
          // yet. Ask again shortly (the server stays the only judge of time).
          if (!moved) {
            setTimeout(() => {
              const r = get().round;
              if (r?.id === fresh.id && r.clue_number === fresh.clue_number) void get().timeUp();
            }, 1500);
          }
        } catch (e) {
          fail(e);
        }
      },

      next: () => get().start(),

      backToSetup() {
        set({ phase: "setup", round: null, result: null, feedback: null, pending: false, errorMessage: null });
      },
    };
  });
}

export type GameStore = ReturnType<typeof createGameStore>;
