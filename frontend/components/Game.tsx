"use client";

import { AnimatePresence, MotionConfig } from "framer-motion";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { gameStore, useGame } from "@/lib/useGame";
import PlayScreen from "./PlayScreen";
import ResultScreen from "./ResultScreen";
import SetupScreen from "./SetupScreen";
import { ErrorScreen, LoadingScreen, RestingScreen } from "./StatusScreens";
import Backdrop from "./Backdrop";

/** Top-level screen switcher. All game logic lives in the store (lib/store.ts). */
export default function Game() {
  const s = useGame((x) => x);
  const [warming, setWarming] = useState(false);
  const [slowHint, setSlowHint] = useState(false);
  const [posters, setPosters] = useState<string[]>([]);

  // Read storage after hydration; ping the backend so a sleeping free server wakes up
  // while the player is still choosing filters.
  useEffect(() => {
    gameStore.getState().hydrate();
    let done = false;
    const t = setTimeout(() => !done && setWarming(true), 1500);
    api.health().catch(() => {}).finally(() => {
      done = true;
      clearTimeout(t);
      setWarming(false);
    });
    return () => clearTimeout(t);
  }, []);

  // Decorative poster wall for the chosen language.
  useEffect(() => {
    let alive = true;
    api.posters(s.filters.language).then((p) => alive && setPosters(p)).catch(() => {});
    return () => {
      alive = false;
    };
  }, [s.filters.language]);

  useEffect(() => {
    if (s.phase !== "loading") return;
    const t = setTimeout(() => setSlowHint(true), 2500);
    return () => {
      clearTimeout(t);
      setSlowHint(false);
    };
  }, [s.phase]);

  const showPlay = (s.phase === "playing" || s.phase === "revealing") && s.round;

  return (
    <MotionConfig reducedMotion="user">
      {/* The poster wall is never shown during play: its films come from the same pool as
          the answer, so it could act as an accidental hint. */}
      <Backdrop posters={showPlay ? [] : posters} focusPoster={s.phase === "result" ? s.result?.answer.poster : null} />
      <main className="relative z-10">
        <AnimatePresence mode="wait">
          {s.phase === "setup" && <SetupScreen key="setup" filters={s.filters} onChange={s.setFilters} onStart={s.start} warming={warming} />}
          {s.phase === "loading" && <LoadingScreen key="loading" slowHint={slowHint} />}
          {showPlay && (
            <PlayScreen
              key={`play-${s.round!.id}`}
              round={s.round!}
              feedback={s.feedback}
              pending={s.pending}
              revealing={s.phase === "revealing"}
              offsetMs={s.offsetMs}
              session={s.session}
              onGuess={s.guess}
              onSkip={s.skip}
              onTimeUp={s.timeUp}
            />
          )}
          {s.phase === "result" && s.result && (
            <ResultScreen key={`result-${s.result.round.id}`} result={s.result} session={s.session} onNext={s.next} onChangeFilters={s.backToSetup} />
          )}
          {s.phase === "resting" && <RestingScreen key="resting" until={s.restingUntil ?? 0} onRetry={s.start} onBack={s.backToSetup} />}
          {s.phase === "error" && <ErrorScreen key="error" message={s.errorMessage ?? "Something went wrong."} onRetry={s.start} onBack={s.backToSetup} />}
        </AnimatePresence>
      </main>
    </MotionConfig>
  );
}
