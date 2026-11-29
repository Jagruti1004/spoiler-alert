"use client";

import { motion } from "framer-motion";
import { useEffect, useState } from "react";
import { LOADING_LINES, pick } from "@/lib/copy";

const fade = { initial: { opacity: 0, scale: 0.97 }, animate: { opacity: 1, scale: 1 }, exit: { opacity: 0, scale: 1.02 }, transition: { duration: 0.35 } };

/** Shown while a round is being prepared (instant when prefetched, ~5-10 s when live). */
export function LoadingScreen({ slowHint }: { slowHint: boolean }) {
  const [i, setI] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setI((x) => x + 1), 1800);
    return () => clearInterval(id);
  }, []);
  return (
    <motion.div {...fade} className="grid min-h-dvh place-items-center px-4" role="status" aria-live="polite">
      <div className="text-center">
        {/* an original take on a film-leader countdown */}
        <div aria-hidden className="relative mx-auto h-28 w-28">
          <div className="absolute inset-0 rounded-full border-2 border-white/15" />
          <div className="absolute inset-3 rounded-full border border-white/10" />
          <div className="absolute inset-0 animate-spin rounded-full border-2 border-transparent border-t-red [animation-duration:1.4s]" />
          <span className="font-display absolute inset-0 grid place-items-center text-5xl text-text/90">{3 - (i % 3)}</span>
        </div>
        <motion.p key={i} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="mt-6 text-lg text-muted">
          {pick(LOADING_LINES, i)}
        </motion.p>
        {slowHint && i < 8 && <p className="mt-2 text-sm text-muted/70">Fresh clues take a few seconds. The next movie will be ready instantly.</p>}
        {/* ~15 s+: we're queued behind the free tier's per-minute limit (DECISIONS_LOG B12) */}
        {i >= 8 && (
          <p className="mt-2 text-sm text-gold/80">
            The free clue writer is busy with other players. You&apos;re in the queue, this can take up to a minute.
          </p>
        )}
      </div>
    </motion.div>
  );
}

function mmss(ms: number): string {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Free LLM quota used up (backend 503 clue_writer_resting). */
export function RestingScreen({ until, onRetry, onBack }: { until: number; onRetry: () => void; onBack: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);
  const left = until - now;
  return (
    <motion.div {...fade} className="grid min-h-dvh place-items-center px-4">
      <div className="glass max-w-md rounded-2xl p-8 text-center">
        <p className="text-5xl" aria-hidden>😴</p>
        <h2 className="font-display mt-3 text-4xl">The clue writer is resting</h2>
        <p className="mt-3 text-muted">We run on free AI quota, and it&apos;s used up for now. Come back soon!</p>
        <p className="font-display mt-5 text-5xl text-red" role="timer" aria-label={`Back in about ${mmss(left)}`}>
          {left > 0 ? mmss(left) : "Ready"}
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <button onClick={onRetry} className="btn-primary h-11 rounded-xl px-5 font-semibold" disabled={left > 0}>
            Try again
          </button>
          <button onClick={onBack} className="btn-ghost h-11 rounded-xl px-5">
            Back
          </button>
        </div>
      </div>
    </motion.div>
  );
}

export function ErrorScreen({ message, onRetry, onBack }: { message: string; onRetry: () => void; onBack: () => void }) {
  return (
    <motion.div {...fade} className="grid min-h-dvh place-items-center px-4">
      <div className="glass max-w-md rounded-2xl p-8 text-center" role="alert">
        <p className="text-5xl" aria-hidden>🎞️</p>
        <h2 className="font-display mt-3 text-4xl">The film got stuck</h2>
        <p className="mt-3 text-muted">{message}</p>
        <div className="mt-6 flex justify-center gap-3">
          <button onClick={onRetry} className="btn-primary h-11 rounded-xl px-5 font-semibold">
            Try again
          </button>
          <button onClick={onBack} className="btn-ghost h-11 rounded-xl px-5">
            Back
          </button>
        </div>
      </div>
    </motion.div>
  );
}
