"use client";

import { animate, motion, useMotionValue, useTransform } from "framer-motion";
import { useEffect, useRef, useState } from "react";
import { eventTrail, fmtPoints } from "@/lib/format";
import type { EventKind, ResultView } from "@/lib/types";
import { Credits, SessionChip, Wordmark } from "./Brand";

const EVENT_LABEL: Record<EventKind, string> = { wrong: "❌ wrong guess", skip: "⏭️ skipped", timeout: "⏰ timed out", correct: "✅ got it" };

function CountUp({ to }: { to: number }) {
  const v = useMotionValue(0);
  const text = useTransform(v, (x) => fmtPoints(Math.round(x * 10) / 10));
  useEffect(() => {
    const c = animate(v, to, { duration: 1.1, ease: [0.2, 0.8, 0.2, 1] });
    return () => c.stop();
  }, [to, v]);
  return <motion.span>{text}</motion.span>;
}

export default function ResultScreen({
  result,
  session,
  onNext,
  onChangeFilters,
}: {
  result: ResultView;
  session: { rounds: number; points: number };
  onNext: () => void;
  onChangeFilters: () => void;
}) {
  const { answer, round } = result;
  const won = round.state === "won";
  const solvedAt = won ? round.events.length : null;
  const [copied, setCopied] = useState(false);
  const nextRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    nextRef.current?.focus({ preventScroll: true });
  }, []);

  const share = async () => {
    const text = result.share_line;
    try {
      if (navigator.share) {
        await navigator.share({ text });
        return;
      }
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      /* user cancelled the share sheet */
    }
  };

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.5 }} className="mx-auto max-w-3xl px-4 pt-4">
      <header className="flex items-center justify-between">
        <Wordmark />
        <SessionChip rounds={session.rounds} points={session.points} />
      </header>

      <section className="mt-8 flex flex-col items-center gap-6 sm:flex-row sm:items-end sm:gap-8" aria-live="polite">
        <motion.div
          initial={{ opacity: 0, scale: 0.85, rotate: -4 }}
          animate={{ opacity: 1, scale: 1, rotate: 0 }}
          transition={{ type: "spring", stiffness: 160, damping: 18, delay: 0.1 }}
          className="relative w-48 shrink-0 sm:w-60"
        >
          <div aria-hidden className={`absolute -inset-6 rounded-[2rem] blur-3xl ${won ? "bg-green/25" : "bg-red/25"}`} />
          {answer.poster ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={answer.poster} alt={`Poster of ${answer.title}`} className="relative aspect-[2/3] w-full rounded-2xl object-cover shadow-2xl shadow-black/70 ring-1 ring-white/15" />
          ) : (
            <div className="relative grid aspect-[2/3] w-full place-items-center rounded-2xl bg-surface-2 text-6xl ring-1 ring-white/15">🎬</div>
          )}
        </motion.div>

        <div className="text-center sm:text-left">
          <motion.p initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.25 }} className={`font-display text-2xl tracking-widest ${won ? "text-green" : "text-red"}`}>
            {won ? `Got it on clue ${solvedAt}` : "Stumped! The answer was"}
          </motion.p>
          <motion.h2 initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.35 }} className="font-display mt-1 text-5xl leading-[0.95] text-balance sm:text-7xl">
            {answer.title}
          </motion.h2>
          {answer.year && <p className="mt-1 text-lg text-muted">{answer.year}</p>}
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.5 }} className="mt-4 flex items-baseline justify-center gap-3 sm:justify-start">
            <span className="font-display text-6xl text-gold">
              <CountUp to={round.score} />
            </span>
            <span className="text-muted">pts</span>
            <span className="text-2xl" aria-label="Your moves">{eventTrail(round.events)}</span>
          </motion.div>
          <div className="mt-6 flex flex-wrap justify-center gap-3 sm:justify-start">
            <button ref={nextRef} onClick={onNext} className="btn-primary font-display h-12 rounded-xl px-6 text-xl tracking-wider">
              Next movie ▶
            </button>
            <button onClick={share} className="btn-ghost h-12 rounded-xl px-5 font-semibold">
              {copied ? "Copied!" : "Share"}
            </button>
            <button onClick={onChangeFilters} className="btn-ghost h-12 rounded-xl px-5 text-sm">
              Change filters
            </button>
          </div>
          <p className="sr-only" aria-live="polite">{copied ? "Result copied to clipboard" : ""}</p>
        </div>
      </section>

      <section className="mt-12" aria-label="All ten clues">
        <h3 className="font-display text-2xl text-muted">The clues, explained</h3>
        <ol className="mt-3 space-y-2">
          {result.clues.map((c, i) => {
            const ev = round.events[i] as EventKind | undefined;
            return (
              <motion.li
                key={c.number}
                initial={{ opacity: 0, x: -12 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: 0.6 + i * 0.05 }}
                className={`rounded-xl border px-4 py-3 ${ev === "correct" ? "border-green/40 bg-green/[0.07]" : "border-line bg-white/[0.03]"}`}
              >
                <div className="flex gap-3">
                  <span className="font-display w-5 text-lg text-text/70">{c.number}</span>
                  <div className="flex-1">
                    <p className="text-sm sm:text-base">{c.text}</p>
                    <details className="group mt-1">
                      <summary className="cursor-pointer text-xs text-muted hover:text-text">Why it&apos;s true</summary>
                      <blockquote className="mt-2 border-l-2 border-red/60 pl-3 text-xs text-muted italic">“{c.evidence_excerpt}”</blockquote>
                    </details>
                  </div>
                  {ev && <span className="shrink-0 text-xs whitespace-nowrap text-muted">{EVENT_LABEL[ev]}</span>}
                </div>
              </motion.li>
            );
          })}
        </ol>
        <p className="mt-3 text-xs text-muted">
          Plot source:{" "}
          <a href={result.source.url} target="_blank" rel="noreferrer" className="underline hover:text-text">
            Wikipedia, “{result.source.title}”
          </a>{" "}
          ({result.source.license}). Quotes are short excerpts; clues are our own words.
        </p>
      </section>

      <Credits />
    </motion.div>
  );
}
