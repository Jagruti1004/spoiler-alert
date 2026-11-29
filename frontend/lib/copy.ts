// Cheeky UI copy. Picked by sequence number (not Math.random) so renders are stable.
import type { FeedbackKind } from "./store";

export const FEEDBACK: Record<FeedbackKind, string[]> = {
  wrong: ["Nope. Plot twist: wrong.", "Different movie, we promise.", "Bold guess. Wrong, but bold.", "Not that one. Next clue!"],
  skip: ["Skipped. Here's a juicier clue.", "Fair, that one was vague.", "Next clue, coming right up."],
  timeout: ["Time's up! Here's another clue.", "The clock won that one. Next clue!"],
  late: ["Too late! That clue had already expired."],
  correct: ["Nailed it!", "Spoiler confirmed!", "You've clearly seen it."],
};

export const LOADING_LINES = [
  "Reading the plot so you don't have to…",
  "Removing spoilers (ironic, we know)…",
  "Explaining the movie badly, on purpose…",
  "Checking every clue against the plot…",
  "Hiding the title from the clue writer…",
  "Rolling the film…",
];

export function pick(lines: string[], seq: number): string {
  return lines[Math.abs(seq) % lines.length];
}
