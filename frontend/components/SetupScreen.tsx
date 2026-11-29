"use client";

import { motion } from "framer-motion";
import { DECADES, type Decade, type Filters, type Language } from "@/lib/types";
import { Credits, Wordmark } from "./Brand";

const LANGS: { value: Language; label: string }[] = [
  { value: "hi", label: "Hindi" },
  { value: "en", label: "English" },
  { value: "both", label: "Both" },
];

export default function SetupScreen({
  filters,
  onChange,
  onStart,
  warming,
}: {
  filters: Filters;
  onChange: (f: Filters) => void;
  onStart: () => void;
  warming: boolean;
}) {
  const toggle = (d: Decade) => {
    const has = filters.decades.includes(d);
    const decades = has ? filters.decades.filter((x) => x !== d) : [...filters.decades, d];
    onChange({ ...filters, decades: DECADES.filter((x) => decades.includes(x)) });
  };
  const canStart = filters.decades.length > 0;

  return (
    <div className="mx-auto flex min-h-dvh max-w-3xl flex-col px-4 pt-[12vh]">
      <motion.div initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease: [0.2, 0.8, 0.2, 1] }} className="text-center">
        <h1>
          <Wordmark size="xl" />
          <span className="sr-only">Spoiler Alert</span>
        </h1>
        <p className="mx-auto mt-5 max-w-md text-lg text-muted">
          Movies explained <em className="text-text not-italic">badly</em>. Guess the film from 10 clues, from vague to obvious. Every clue is true to the plot.
        </p>
      </motion.div>

      <motion.form
        initial={{ opacity: 0, y: 24 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.7, delay: 0.12, ease: [0.2, 0.8, 0.2, 1] }}
        onSubmit={(e) => {
          e.preventDefault();
          if (canStart) onStart();
        }}
        className="glass mx-auto mt-10 w-full max-w-xl rounded-2xl p-5 sm:p-7"
      >
        <fieldset>
          <legend className="font-display text-xl text-muted">Decades</legend>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {DECADES.map((d) => {
              const on = filters.decades.includes(d);
              return (
                <button
                  key={d}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(d)}
                  className={`h-12 rounded-xl border text-base font-semibold transition-all ${
                    on ? "border-red bg-red/15 text-text shadow-[0_0_24px_-8px_var(--red-glow)]" : "border-line bg-white/5 text-muted hover:text-text"
                  }`}
                >
                  {d}
                </button>
              );
            })}
          </div>
          {!canStart && <p className="mt-2 text-sm text-red" role="alert">Pick at least one decade.</p>}
        </fieldset>

        <fieldset className="mt-6">
          <legend className="font-display text-xl text-muted">Language</legend>
          <div role="radiogroup" aria-label="Language" className="mt-3 grid grid-cols-3 gap-2 rounded-xl bg-black/30 p-1">
            {LANGS.map((l) => {
              const on = filters.language === l.value;
              return (
                <button
                  key={l.value}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  onClick={() => onChange({ ...filters, language: l.value })}
                  className={`relative h-11 rounded-lg text-sm font-semibold transition-colors ${on ? "text-text" : "text-muted hover:text-text"}`}
                >
                  {on && <motion.span layoutId="lang-pill" className="absolute inset-0 rounded-lg bg-white/12 ring-1 ring-white/15" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
                  <span className="relative">{l.label}</span>
                </button>
              );
            })}
          </div>
        </fieldset>

        <button type="submit" disabled={!canStart} className="btn-primary font-display mt-7 h-14 w-full rounded-xl text-2xl tracking-wider">
          ▶ Start
        </button>

        <ul className="mt-5 grid gap-1 text-sm text-muted sm:grid-cols-3 sm:text-center">
          <li>🎞️ 10 clues, vague → obvious</li>
          <li>⏱️ 30 seconds per clue</li>
          <li>⭐ 10 pts · wrong −1 · skip −0.5</li>
        </ul>
      </motion.form>

      {warming && (
        <p role="status" className="mt-4 text-center text-sm text-muted">
          <span className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-gold align-middle" />
          Warming up the projector… free servers nap when nobody&apos;s watching (up to a minute).
        </p>
      )}

      <div className="mt-auto">
        <Credits />
      </div>
    </div>
  );
}
