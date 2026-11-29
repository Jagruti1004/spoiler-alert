// Shapes of the FastAPI backend's JSON (see backend/app/api.py).

export const DECADES = ["1990s", "2000s", "2010s", "2020s"] as const;
export type Decade = (typeof DECADES)[number];
export type Language = "hi" | "en" | "both";

export interface Filters {
  decades: Decade[];
  language: Language;
}

export type EventKind = "wrong" | "skip" | "timeout" | "correct";

export interface RoundView {
  id: string;
  state: "active" | "won" | "lost";
  clue_number: number;
  clues: string[]; // revealed so far
  score: number;
  events: EventKind[];
  timer: {
    deadline: string | null; // ISO; countdown target (display only)
    server_now: string; // ISO; used to correct for the browser's clock
    seconds_per_clue: number;
  };
}

export interface ActionResult {
  round: RoundView;
  correct: boolean | null;
}

export interface SearchResult {
  tmdb_id: number;
  title: string;
  year: number | null;
  poster: string | null;
}

/** One page (20) of autocomplete results; the dropdown loads the next on scroll. */
export interface SearchPage {
  results: SearchResult[];
  page: number;
  has_more: boolean;
}

export interface ResultView {
  round: RoundView;
  answer: { tmdb_id: number; title: string; year: number | null; poster: string | null };
  clues: { number: number; text: string; evidence_excerpt: string }[];
  share_line: string;
  source: { title: string; url: string; license: string };
}

export interface Stats {
  rounds_played: number;
  solve_rate: number | null;
  avg_clue_when_solved: number | null;
  avg_score_when_solved: number | null;
}
