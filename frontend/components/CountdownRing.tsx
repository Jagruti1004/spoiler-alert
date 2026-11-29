"use client";

import { useEffect, useRef, useState } from "react";
import { remainingMs } from "@/lib/format";

const R = 26;
const CIRC = 2 * Math.PI * R;
const WARN_SECONDS = 5;
// The server accepts guesses up to 2 s after the deadline (network grace). We ask it for
// the auto-skip just after that, so a guess sent at 0.5 s left is never wrongly refused.
export const GRACE_MS = 2200;

/** Display-only countdown. The server decides when a clue has really timed out;
 *  this ring just shows the time and pokes the server (`onExpire`) when it reaches zero. */
export default function CountdownRing({
  deadline,
  offsetMs,
  totalSeconds,
  onExpire,
}: {
  deadline: string | null;
  offsetMs: number;
  totalSeconds: number;
  onExpire: () => void;
}) {
  const [now, setNow] = useState(() => Date.now());
  const fired = useRef<string | null>(null);
  const onExpireRef = useRef(onExpire);
  useEffect(() => {
    onExpireRef.current = onExpire;
  }, [onExpire]);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(id);
  }, []);

  const ms = remainingMs(deadline, offsetMs, now);
  const seconds = Math.ceil(ms / 1000);
  const warn = seconds <= WARN_SECONDS;

  useEffect(() => {
    if (!deadline || ms > 0 || fired.current === deadline) return;
    fired.current = deadline; // once per clue
    const t = setTimeout(() => onExpireRef.current(), GRACE_MS);
    return () => clearTimeout(t);
  }, [deadline, ms]);

  const progress = Math.min(1, ms / (totalSeconds * 1000));
  const stroke = warn ? "var(--red)" : "var(--text)";

  return (
    <div className={`relative h-16 w-16 shrink-0 ${warn && ms > 0 ? "pulse-warn" : ""}`}>
      <svg viewBox="0 0 64 64" className="h-full w-full -rotate-90" aria-hidden>
        <circle cx="32" cy="32" r={R} fill="rgb(0 0 0 / 0.4)" stroke="rgb(255 255 255 / 0.1)" strokeWidth="5" />
        <circle
          cx="32"
          cy="32"
          r={R}
          fill="none"
          stroke={stroke}
          strokeWidth="5"
          strokeLinecap="round"
          strokeDasharray={CIRC}
          strokeDashoffset={CIRC * (1 - progress)}
          style={{ transition: "stroke-dashoffset 0.1s linear, stroke 0.3s ease" }}
        />
      </svg>
      <span
        role="timer"
        aria-label={ms > 0 ? `${seconds} seconds left on this clue` : "Time's up"}
        className={`font-display absolute inset-0 grid place-items-center text-2xl ${warn ? "text-red" : "text-text"}`}
      >
        {ms > 0 ? seconds : "0"}
      </span>
      {/* screen readers: announce only the warning and the end, not every second */}
      <span className="sr-only" aria-live="polite">
        {seconds === WARN_SECONDS ? "5 seconds left" : ms === 0 && deadline ? "Time's up" : ""}
      </span>
    </div>
  );
}
