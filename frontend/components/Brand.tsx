import { fmtPoints } from "@/lib/format";

/** Original wordmark: "SPOILER" with a crimson redaction bar (it slides away on hover). */
export function Wordmark({ size = "md" }: { size?: "md" | "xl" }) {
  const cls = size === "xl" ? "text-6xl sm:text-8xl" : "text-2xl sm:text-3xl";
  return (
    <span className={`font-display ${cls} leading-none select-none`}>
      <span className="redacted text-text">Spoiler</span> <span className="text-red">Alert</span>
    </span>
  );
}

export function SessionChip({ rounds, points }: { rounds: number; points: number }) {
  if (!rounds) return null;
  return (
    <span className="glass rounded-full px-3 py-1 text-xs text-muted" aria-label={`Session: ${rounds} movies, ${fmtPoints(points)} points`}>
      🎬 {rounds} · <span className="font-semibold text-text">{fmtPoints(points)} pts</span>
    </span>
  );
}

/** Attribution required by TMDB's terms and Wikipedia's CC BY-SA licence. */
export function Credits() {
  return (
    <footer className="mx-auto mt-10 flex max-w-2xl flex-col items-center gap-2 px-4 pb-8 text-center text-[11px] leading-relaxed text-muted">
      <a href="https://www.themoviedb.org/" target="_blank" rel="noreferrer" className="opacity-80 hover:opacity-100">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/tmdb-logo.svg" alt="TMDB" className="h-3" />
      </a>
      <p>This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
      <p>
        Clues are grounded in plot summaries from{" "}
        <a className="underline hover:text-text" href="https://en.wikipedia.org/" target="_blank" rel="noreferrer">
          Wikipedia
        </a>{" "}
        (CC BY-SA 4.0). Non-commercial project.
      </p>
    </footer>
  );
}
