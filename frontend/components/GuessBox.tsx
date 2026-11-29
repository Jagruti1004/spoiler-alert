"use client";

import { useEffect, useId, useState } from "react";
import type { Api } from "@/lib/api";
import type { SearchResult } from "@/lib/types";

const DEBOUNCE_MS = 250;

/** Accessible autocomplete (WAI-ARIA combobox pattern). Type → pick a movie → lock it in.
 *  Picking and submitting are separate steps so a stray tap can't burn your one guess. */
export default function GuessBox({
  search,
  onGuess,
  disabled,
  points,
  inputRef,
}: {
  search: Api["search"];
  onGuess: (m: SearchResult) => void;
  disabled: boolean;
  points: string;
  inputRef: React.RefObject<HTMLInputElement | null>;
}) {
  const [query, setQuery] = useState("");
  // Results remember which query they answer, so "loading" is derived, not stored.
  const [found, setFound] = useState<{ q: string; results: SearchResult[] }>({ q: "", results: [] });
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const [selected, setSelected] = useState<SearchResult | null>(null);
  const listId = useId();

  const q = query.trim();
  const wantSearch = !selected && q.length >= 2;
  const results = wantSearch ? found.results : []; // keep showing the last list while typing
  const loading = wantSearch && found.q !== q;

  useEffect(() => {
    if (!wantSearch) return;
    const ctrl = new AbortController();
    const t = setTimeout(async () => {
      try {
        const r = await search(q, ctrl.signal);
        setFound({ q, results: r });
        setOpen(true);
        setActive(r.length ? 0 : -1);
      } catch {
        /* aborted by a newer keystroke, or offline: keep the old list */
      }
    }, DEBOUNCE_MS);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [q, wantSearch, search]);

  const choose = (m: SearchResult) => {
    setSelected(m);
    setQuery(m.year ? `${m.title} (${m.year})` : m.title);
    setOpen(false);
  };

  const submit = () => {
    if (!selected || disabled) return;
    onGuess(selected);
    setSelected(null);
    setQuery("");
    setFound({ q: "", results: [] });
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown" && results.length) {
      e.preventDefault();
      setOpen(true);
      setActive((a) => (a + 1) % results.length);
    } else if (e.key === "ArrowUp" && results.length) {
      e.preventDefault();
      setActive((a) => (a <= 0 ? results.length - 1 : a - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (open && active >= 0 && results[active]) choose(results[active]);
      else submit();
    } else if (e.key === "Escape") {
      setOpen(false);
    }
  };

  const showList = open && wantSearch;

  return (
    <div className="relative w-full">
      <label htmlFor={`${listId}-input`} className="sr-only">
        Guess the movie
      </label>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <input
            id={`${listId}-input`}
            ref={inputRef}
            role="combobox"
            aria-expanded={showList}
            aria-controls={listId}
            aria-autocomplete="list"
            aria-activedescendant={showList && active >= 0 ? `${listId}-opt-${active}` : undefined}
            autoComplete="off"
            spellCheck={false}
            disabled={disabled}
            value={query}
            placeholder="Type a movie title…"
            onChange={(e) => {
              setQuery(e.target.value);
              setSelected(null);
            }}
            onFocus={() => results.length && setOpen(true)}
            onBlur={() => setTimeout(() => setOpen(false), 120)}
            onKeyDown={onKeyDown}
            className="glass h-12 w-full rounded-xl px-4 pr-10 text-base text-text placeholder:text-muted/70 focus:border-white/30 focus:outline-none disabled:opacity-50"
          />
          {loading && (
            <span aria-hidden className="absolute top-1/2 right-3 h-4 w-4 -translate-y-1/2 animate-spin rounded-full border-2 border-white/20 border-t-white/80" />
          )}
        </div>
        <button type="button" onClick={submit} disabled={!selected || disabled} className="btn-primary h-12 shrink-0 rounded-xl px-5 font-semibold">
          Guess <span className="hidden text-white/75 sm:inline">· {points}</span>
        </button>
      </div>

      {showList && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Matching movies"
          className="glass absolute z-20 mt-2 max-h-80 w-full overflow-y-auto rounded-xl p-1 shadow-2xl shadow-black/60"
        >
          {results.length === 0 && found.q === q && <li className="px-3 py-3 text-sm text-muted">No matches. Try another spelling.</li>}
          {results.map((m, i) => (
            <li
              key={m.tmdb_id}
              id={`${listId}-opt-${i}`}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => choose(m)}
              onMouseEnter={() => setActive(i)}
              className={`flex cursor-pointer items-center gap-3 rounded-lg px-2 py-2 ${i === active ? "bg-white/10" : ""}`}
            >
              {m.poster ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={m.poster} alt="" className="h-12 w-8 rounded object-cover" />
              ) : (
                <span aria-hidden className="grid h-12 w-8 place-items-center rounded bg-white/5 text-xs">🎬</span>
              )}
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium text-text">{m.title}</span>
                <span className="text-xs text-muted">{m.year ?? "year unknown"}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
