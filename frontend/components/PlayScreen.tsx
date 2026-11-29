"use client";

import { AnimatePresence, motion } from "framer-motion";
import { useEffect, useRef } from "react";
import { api } from "@/lib/api";
import { FEEDBACK, pick } from "@/lib/copy";
import { fmtPoints, pointsRemaining } from "@/lib/format";
import type { Feedback } from "@/lib/store";
import type { EventKind, RoundView, SearchResult } from "@/lib/types";
import { SessionChip, Wordmark } from "./Brand";
import CountdownRing from "./CountdownRing";
import GuessBox from "./GuessBox";

const PIP_COLOR: Record<EventKind, string> = {
  wrong: "bg-red",
  skip: "bg-white/40",
  timeout: "bg-gold",
  correct: "bg-green",
};

const FEEDBACK_STYLE: Record<Feedback["kind"], string> = {
  wrong: "border-red/50 bg-red/15",
  late: "border-gold/50 bg-gold/10",
  timeout: "border-gold/50 bg-gold/10",
  skip: "border-white/20 bg-white/5",
  correct: "border-green/50 bg-green/15",
};

export default function PlayScreen({
  round,
  feedback,
  pending,
  revealing,
  offsetMs,
  session,
  onGuess,
  onSkip,
  onTimeUp,
}: {
  round: RoundView;
  feedback: Feedback | null;
  pending: boolean;
  revealing: boolean;
  offsetMs: number;
  session: { rounds: number; points: number };
  onGuess: (m: SearchResult) => void;
  onSkip: () => void;
  onTimeUp: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const current = round.clues[round.clue_number - 1];
  const earlier = round.clues.slice(0, round.clue_number - 1);
  const points = pointsRemaining(round.events);
  const locked = pending || revealing || round.state !== "active";

  // "/" jumps to the guess box (like many search UIs), unless already typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && document.activeElement !== inputRef.current) {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // keep focus in the guess box as clues advance (keyboard players never have to tab back)
  useEffect(() => {
    if (!locked) inputRef.current?.focus({ preventScroll: true });
  }, [round.clue_number, locked]);

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, scale: 0.98 }}
      transition={{ duration: 0.4 }}
      className="mx-auto flex min-h-dvh max-w-2xl flex-col px-4 pt-4 pb-6"
    >
      <header className="flex items-center justify-between">
        <Wordmark />
        <SessionChip rounds={session.rounds} points={session.points} />
      </header>

      {/* status bar: clue counter + pips, score, timer */}
      <div className="mt-6 flex items-center gap-4">
        <div className="flex-1">
          <p className="font-display text-xl text-muted">
            Clue <span className="text-text">{round.clue_number}</span> / 10
          </p>
          <ol className="mt-2 flex gap-1.5" aria-label="Clue progress">
            {Array.from({ length: 10 }, (_, i) => {
              const ev = round.events[i];
              const isCurrent = i === round.clue_number - 1 && round.state === "active";
              return (
                <li
                  key={i}
                  aria-label={`Clue ${i + 1}: ${ev ?? (isCurrent ? "current" : "not revealed")}`}
                  className={`h-1.5 flex-1 rounded-full transition-colors duration-500 ${
                    ev ? PIP_COLOR[ev] : isCurrent ? "bg-text" : "bg-white/12"
                  }`}
                />
              );
            })}
          </ol>
        </div>
        <div className="text-right">
          <p className="font-display text-xl text-muted">Points</p>
          <motion.p key={points} initial={{ scale: 1.3, color: "#ff3b47" }} animate={{ scale: 1, color: "#f5f2ec" }} className="font-display text-3xl leading-none" aria-live="polite" aria-label={`${fmtPoints(points)} points available`}>
            {fmtPoints(points)}
          </motion.p>
        </div>
        {round.state === "active" && (
          <CountdownRing deadline={round.timer.deadline} offsetMs={offsetMs} totalSeconds={round.timer.seconds_per_clue} onExpire={onTimeUp} />
        )}
      </div>

      {/* feedback toast */}
      <div className="mt-4 min-h-12" aria-live="assertive" aria-atomic>
        <AnimatePresence mode="popLayout" initial={false}>
          {feedback && (
            <motion.p
              key={feedback.seq}
              initial={{ opacity: 0, y: -10, scale: 0.96 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -6 }}
              transition={{ type: "spring", stiffness: 420, damping: 30 }}
              className={`rounded-xl border px-4 py-2.5 text-sm font-medium ${FEEDBACK_STYLE[feedback.kind]}`}
            >
              {feedback.kind === "wrong" && feedback.guess ? <span className="text-muted">“{feedback.guess}” · </span> : null}
              {pick(FEEDBACK[feedback.kind], feedback.seq)}
            </motion.p>
          )}
        </AnimatePresence>
      </div>

      {/* the clue card */}
      <section aria-label={`Clue ${round.clue_number}`} className="relative mt-2">
        <AnimatePresence mode="popLayout">
          <motion.article
            key={round.clue_number}
            initial={{ opacity: 0, y: 30, scale: 0.94, filter: "blur(8px)" }}
            animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, y: -20, scale: 0.97, filter: "blur(6px)" }}
            transition={{ duration: 0.55, ease: [0.2, 0.8, 0.2, 1] }}
            className={`glass relative overflow-hidden rounded-2xl p-6 sm:p-8`}
          >
            <div aria-hidden className="absolute -top-24 -right-24 h-56 w-56 rounded-full bg-red/20 blur-3xl" />
            <p className="font-display relative text-lg tracking-widest text-red">Clue {round.clue_number}</p>
            <p className="relative mt-2 text-2xl leading-snug font-medium text-balance sm:text-3xl" aria-live="polite">
              {current}
            </p>
          </motion.article>
        </AnimatePresence>
      </section>

      {/* actions */}
      <div key={feedback?.kind === "wrong" ? feedback.seq : "steady"} className={`mt-5 ${feedback?.kind === "wrong" ? "shake" : ""}`}>
        <GuessBox search={api.search} onGuess={onGuess} disabled={locked} points={`${fmtPoints(points)} pts`} inputRef={inputRef} />
        <div className="mt-3 flex items-center justify-between gap-3">
          <p className="text-xs text-muted">
            One guess per clue<span className="hidden sm:inline"> · press <kbd className="rounded bg-white/10 px-1">/</kbd> to type</span>
          </p>
          <button type="button" onClick={onSkip} disabled={locked} className="btn-ghost h-10 rounded-xl px-4 text-sm font-semibold">
            Skip <span className="text-muted">−0.5</span>
          </button>
        </div>
      </div>

      {/* earlier clues */}
      {earlier.length > 0 && (
        <section className="mt-8" aria-label="Earlier clues">
          <h2 className="font-display text-lg text-muted">Earlier clues</h2>
          <ol className="mt-2 space-y-2">
            {earlier
              .map((c, i) => ({ c, n: i + 1 }))
              .reverse()
              .map(({ c, n }) => (
                <motion.li
                  key={n}
                  layout
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  className="flex gap-3 rounded-xl border border-line bg-white/[0.03] px-4 py-3 text-sm text-muted"
                >
                  <span className="font-display text-base text-text/70">{n}</span>
                  <span className="flex-1">{c}</span>
                  {round.events[n - 1] && <span aria-label={round.events[n - 1]}>{{ wrong: "❌", skip: "⏭️", timeout: "⏰", correct: "✅" }[round.events[n - 1]]}</span>}
                </motion.li>
              ))}
          </ol>
        </section>
      )}
    </motion.div>
  );
}
