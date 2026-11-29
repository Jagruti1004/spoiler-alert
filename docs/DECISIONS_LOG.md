# Decisions log: Spoiler Alert

Every meaningful choice: the decision, the alternatives, and why. Newest decisions are at the bottom.
The **Bugs & surprises** section at the end feeds the "real bugs" part of the interview guide.

---

## Scope & setup (2026-11-29, plan approval)

### D1: Name, layout, and what was reused
- **Decision:** the game is called **Spoiler Alert** (renamed from the working title "Plotguessr" at plan approval). It's a monorepo `spoiler-alert/` with `backend/` (FastAPI, uv, Python 3.12), `frontend/` (Next.js, from M3) and `docs/`. From `charades-bot/` I **copied** the Groq provider (throttle, 429/reset-header parsing, the `QuotaExhausted` error, the scripted test provider), ported it from sync to async, and reused the uv + pytest + GitHub Actions layout. `charades-bot/` itself was not modified.
- **Not reused:** charades-bot's Wikidata SPARQL catalog builder. A pre-built movie list is exactly what this brief forbids (see D5).

### D2: Free tiers, verified on 2026-11-29
| Service | What we rely on | Verified how |
|---|---|---|
| **Groq** | 1,000 requests/day and 8,000 tokens/minute **per model** for `gpt-oss-120b`, `gpt-oss-20b` and `qwen3.8-27b`. There is a daily token cap too, but the headers don't expose it (a third-party guide says 200K/day for 120b). No card on file, so it can't auto-bill. | Read the `x-ratelimit-limit-*` headers on a live call to each model |
| **TMDB** | Free API key. **Non-commercial use only.** Requires the logo plus the notice "This product uses the TMDB API but is not endorsed or certified by TMDB". The old 40 requests/10 s limit was officially removed, but we still back off on 429. | TMDB API terms and FAQ |
| **Wikipedia / Wikidata** | Free, no key. Requests need a descriptive User-Agent. Text is **CC BY-SA 4.0**: we credit and link the article and show only short excerpts. | MediaWiki API etiquette |
| **Render (free web service)** | Spins down after 15 minutes without traffic and takes about 1 minute to wake. 750 free hours/month. Ephemeral disk. | render.com/docs/free |
| **Neon (free)** | 100 CU-hours/month per project, 1 GB storage per project, scales to zero after 5 minutes. No overage billing on Free: writes fail instead. | neon.com/docs/introduction/free-tier |
| **Vercel Hobby** | Free, for personal and non-commercial use only. | Vercel docs |
- **Consequence:** Spoiler Alert is a **non-commercial** portfolio project. Making it commercial would need a TMDB commercial agreement first.

### D3: LLM: `openai/gpt-oss-120b` writes clues, `gpt-oss-20b` is the fallback, Qwen is the eval guesser
- **Decision:** clue writing uses `gpt-oss-120b`. If its free quota runs out, we fall back to `gpt-oss-20b`, which has its own separate quota and is also free. The offline eval's "guesser" uses `qwen/qwen3.8-27b`, a different model family, so the model that wrote the clues isn't grading itself.
- **Verified:** a live probe sent strict `response_format: json_schema` to all three models, and all three returned schema-shaped JSON. A community report said `gpt-oss-120b` ignores `json_schema`; that didn't reproduce on 2026-11-29.
- **Alternatives:** Gemini's free tier (it's a second provider, and its free tier allows training on prompts), a local model (can't run on Render's free tier).
- **Never:** a paid model. No paid model or key exists anywhere in the codebase.

### D4: Structured output *and* Pydantic *and* a deterministic validator
- **Decision:** three layers. (1) Groq strict JSON schema, so the reply is valid JSON in the right shape. (2) Pydantic parses it into `ClueSet`. (3) `app/validator.py` checks the *content* with plain string logic.
- **Why:** structured output guarantees the shape but not the truth. Only the deterministic layer can confirm "this quote really is in the plot" or "no title word leaked", and no LLM can argue with it.
- **Schema kept minimal** (no `minItems`/`maxItems`), because strict mode supports only a subset of JSON Schema. The clue count is checked in the validator instead, where the error message can go back to the model.

### D5: No stored catalog; live fetching with short in-memory TTL caches
- **Decision:** movies, plots and metadata are fetched live for every round. `app/cache.py` is an in-process LRU cache with a 10-minute TTL, used only for speed (autocomplete, discover pages). Plot text is never written to the database. The database stores only game data: rounds, clues, events and players.
- **Trade-off:** the first round after a cold start is slower (TMDB → Wikidata → Wikipedia → LLM). Prefetching in M2 hides that for every round after the first.

### D6: One TMDB request for movie details
- **Decision:** `GET /movie/{id}?append_to_response=credits,external_ids` returns details, cast and Wikidata id in **one** request instead of three.

### D7: Plot source route
- **Decision:** TMDB `external_ids.wikidata_id` → Wikidata `wbgetentities` (enwiki sitelink) → one TextExtracts request for the whole article as plain text → `extract_plot_section` takes the `== Plot ==` section (or Synopsis, Plot summary, and so on). The fallback is MediaWiki search for "<title> <year> film", accepted **only** if the hit's title starts with the movie title. That stops us grabbing the novel or the remake.
- **Plots over 900 words** are trimmed at sentence boundaries, to save LLM tokens while keeping sentences quotable. Plots under 150 words make us skip the movie.

### D8: What counts as "well-known"
- **Decision:** `vote_count ≥ 3000` for English and `≥ 250` for Hindi (both configurable in `app/config.py`), sorted by popularity, top 100. Each attempt picks a random page from 1–5, then a random movie on it that the player hasn't seen. With several decades or "Both" languages, each round picks the decade and language uniformly at random, so the much bigger English pool doesn't crowd out Hindi films.
- **Why the Hindi bar is so much lower:** TMDB vote counts for Bollywood are an order of magnitude smaller. Even Kuch Kuch Hota Hai is in the hundreds, not thousands.

### D9: Token budget, and the real capacity limit
- **Measured:** one clue call is about 1,750 prompt tokens plus about 1,700 completion tokens. `gpt-oss` is a reasoning model, and most of the completion is reasoning even at `reasoning_effort: "low"`. A round that needs the repair retry costs about 6.7K tokens.
- **Decision:** `reasoning_effort: "low"`, `max_completion_tokens: 2500`, plots trimmed to 900 words, and a client-side throttle that settles each estimate with the real `usage.total_tokens`.
- **Consequence (important for scaling):** 8K tokens/minute per model ≈ **1–2 new rounds per minute per model**. With two free models, that's about 2–4 rounds/minute for the whole app. This is the first thing that breaks with more players (see the scaling notes in the interview guide). The M2 plan is to route each generation to whichever free model has capacity *right now* instead of waiting, and to make prefetching wait its turn.

### D10: Clue name rules *(your change at plan approval)*
- **Decision:**
  - **Character names** are allowed in any clue. The prompt asks the model to save them for clues 7–10.
  - **Actor names** (from TMDB credits, top 10 billed) are allowed **only in clue 10**. We catch the full name, and the surname alone if it's at least 4 letters, isn't a stopword, and is **not** also part of a character name. Example: an actor surnamed Khan playing "Kabir Khan" may have "Khan" mentioned, because character names are allowed.
  - **Title words** are never allowed in any clue. "Distinctive" means not a stopword (English plus common Hindi function words like *ka/ki/hai*), at least 3 letters, and not a bare number, compared after a tiny plural stemmer. The Latin-script `original_title` is checked too; Devanagari is ignored because it can't appear in an English clue. If a character's name contains a title word, the title rule wins.
- **Removed:** the "no proper nouns in clues 1–6" capitalised-word heuristic.
- **Known gap:** single-word titles made only of common or short words ("Up", "Her", "It") have no distinctive words, so the title check can't catch them, and we rely on the prompt. Accepted.

### D11: Evidence grounding rules
- **Decision:** each clue's `evidence` must appear in the plot after normalising case, accents, curly quotes, punctuation and whitespace. It must be at least 4 words long.
- **Elided quotes are allowed** (a change made after the first live runs; see B2). `"A did X ... then Y"` passes only if every fragment is at least 3 words, the fragments appear in order, and each is within 60 words of the previous one. It's still an exact quote, so this keeps the strict spirit while saving a retry.
- **Repair hint:** when a quote fails, the error message includes the closest real plot sentence (word-level in-order match ≥ 50%), so the retry can copy real text.
- **Known limit:** one quote proves *part* of a clue. For example, the clue "they break in, get caught and are expelled" was backed only by "they break into his office". The eval can measure how often clues go beyond their evidence; the validator can't.

### D12: Scoring
- **Decision:** start at 10. Wrong −1, skip −0.5, timeout −0.5 (same as a skip), floored at 0. A correct guess scores the points remaining. **A round that ends without a correct guess scores 0**, even if points were "remaining". The brief's "correct = points remaining" implies that failing earns nothing.
- Pure functions in `app/scoring.py`. The share line (`🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts`) is built there too, with ⏰ for timeouts.

### D13: No copying the plot into clues
- **Decision:** a clue may not share 6 or more consecutive (normalised) words with the plot. This turns "never reproduce plot text verbatim" into a check that runs on every clue.

### D14: Per-clue timer *(your change at plan approval; built in M2, see `app/game.py`)*
- **Design:** the server stores `clue_shown_at` for the current clue. Deadline = `clue_shown_at + clue_seconds` (default 30, configurable) + 2 s grace. There are no background jobs. Timeouts are applied **lazily**: whenever any request touches the round, the server first works out how many deadlines have passed and records that many `timeout` events (−0.5 each, as auto-skips), ending the round after clue 10. A guess that arrives after the deadline is rejected and reported as a timeout. The client countdown ring is display-only and never pauses.
- **Why lazy:** it's correct even if the player closes the tab, needs no scheduler on a free host that sleeps, and is easy to test with an injected clock.
- **As built (M2):** each missed deadline starts the next clue's timer **at the previous deadline**, not "now". So a player who leaves for five minutes comes back to a lost round, as if the clock had kept running. Every response includes `timer.deadline` (without grace) and `server_now`, so the client can correct for its own clock being off. When the countdown reaches 0, the client calls `GET /rounds/{id}` to collect the auto-skip. A refused late guess still commits the timeouts it triggered.

### D15: Logging and secrets
- **Decision:** JSON-lines logs (`app/logging_setup.py`) with stable event names: `llm_call` (tokens, quota remaining), `clues_failed_validation` (codes), `movie_skipped` (reason), `upstream_failed`.
- **Secrets:** the keys live only in `backend/.env` (gitignored, mode 600) and are loaded as Pydantic `SecretStr`. The TMDB key travels as a query parameter, so the `httpx` logger is set to WARNING (it logs full URLs at INFO), and our `UpstreamError` messages never include URLs. A test checks that the key doesn't appear in error text.

### D16: Retry policy for external services
- **Decision:** TMDB, Wikipedia and Wikidata calls retry 3 times, with backoff of 0.5, 1 and 2 s, on network errors, 429, 5xx **and 200 responses whose body isn't JSON**. Other 4xx errors fail at once. The LLM gets up to 4 attempts, honouring `retry-after`. If Groq asks for a wait over 20 s, we treat it as quota exhausted and move to the next free model, or show the "clue writer is resting" screen.


## Backend API (M2, 2026-11-29)

### D17: The database keeps ids and clues, not movie metadata
- **Decision:** a round row stores `tmdb_id`, the 10 clues with their evidence quotes, `wiki_title` (for attribution), the model and the attempt count. The result screen fetches **title, year and poster live** from TMDB by id, using the 10-minute TTL cache.
- **Why:** this keeps "no stored catalog" true in a way that's easy to defend, at the cost of one extra (usually cached) TMDB call per finished round.
- **The evidence quotes** are short (5–30 word) excerpts tied to the round, stored only so the breakdown can show them. The result response caps each one at 25 words and links the article under CC BY-SA.

### D18: Route each generation to whichever free model has capacity right now
- **Decision:** before calling Groq, the generator asks the throttle which free models (`gpt-oss-120b`, then `gpt-oss-20b`) can take the request **without waiting**, and uses the first one. A model is only waited on if none has spare capacity. The repair retry prefers the model that answered, but switches if that model's per-minute budget is used up.
- **Why:** the 8K tokens/minute limit is **per model** (D9). Using both free models' budgets roughly doubles throughput and removes the 60-second waits seen in M1 (B3). It's still free-only; there's no paid model anywhere.
- **Trade-off:** some rounds come from the smaller 20b model. The eval reports which model produced each round.

### D19: No repeats = server history + the browser's sessionStorage *(your addition)*
- **Decision:** `POST /rounds` accepts `exclude_tmdb_ids`. The frontend (M3) keeps every movie revealed this session in `sessionStorage` and sends the list, capped at the last 500. The server merges it with the player's last 1,000 rounds from the database. A prepared round whose movie is now excluded is deleted rather than served.
- **Why both:** the server history survives tab closes and covers every tab on the device. sessionStorage covers the case where the server can't link requests to the same history (a cleared device token, or a different backend instance with no shared state). Sending the list leaks nothing, because the client only learns a movie's id after its round ends.

### D20: Prefetching = prepared rounds stored in the database
- **Decision:** after a round starts, a background task generates the next round for the same player and filters and stores it as a `prepared` row. The next `POST /rounds` claims it with `SELECT … FOR UPDATE SKIP LOCKED` and starts its timer at that moment. Measured locally: **13 ms** for a prefetched round vs **6.5 s** for a live one.
- **Details:**
  - Only one prefetch runs at a time per process, so live requests get LLM capacity first.
  - If "Next movie" is clicked while a prefetch is still running, we wait for it (up to 45 s) instead of paying for a second generation.
  - Prepared rounds with other filters, or older than 12 h, are deleted.
  - While the clue writer is resting (D23), prepared rounds are **still served**.
- **Why the database and not memory:** prepared rounds survive a Render restart or spin-down, and they're plain game data (an id plus clues).

### D21: Concurrency and stale input
- **Decision:** guess and skip lock the round row (`SELECT … FOR UPDATE`), so two racing clicks are applied one after the other. The client sends `clue_number`, the clue it was looking at. If that's no longer the current clue, the server answers 409 with `stale_clue` (double click) or `time_up` (the timer moved on first) and includes `current_clue`. Finished rounds answer `round_over`.
- **Why `clue_number`:** without it, a late guess meant for clue 3 could be applied to clue 4, and a double-clicked "skip" would skip twice.

### D22: Rate limits
- **Decision:** in-memory token buckets, one per player token **and** one per IP. Creating rounds: 12/min per player (36/min per IP). Play (state, guess, skip, result): 120/min. Search: 90/min. Over the limit returns 429 with `Retry-After`. The IP comes from `X-Forwarded-For` only when `TRUST_FORWARDED_FOR=true` (set on Render, whose proxy sets that header), so nobody can spoof it.
- **Why in memory:** one free instance. With several instances this would move to Redis (scaling notes).

### D23: "The clue writer is resting"
- **Decision:** when every free model's quota is exhausted, `POST /rounds` returns **503** `{"error": {"code": "clue_writer_resting", "retry_after_seconds": N}}` with a `Retry-After` header. The service remembers `resting_until` and stops calling Groq until then, so players aren't kept waiting and quota isn't wasted on doomed calls.

### D24: Anonymous players
- **Decision:** the client generates a random device token and sends it as `X-Player-Token`. The server stores only its SHA-256, so a database leak can't be used to act as a player. There are no accounts, emails or names.

### D25: API tests run against real Postgres
- **Decision:** `tests/test_api.py` uses a real Postgres database (`spoiler_alert_test` locally, a `postgres:16` service container in CI). Row locks, `SKIP LOCKED`, JSONB and partial indexes are Postgres features that SQLite would silently fake or reject. The tests skip, rather than fail, when no database is reachable, so the pure unit tests still run anywhere. The clock, the round preparer and TMDB are injected fakes.

### D26: Eval design
- **Decision:** `uv run spoiler-eval` samples movies evenly over the 8 decade × language combinations. For each movie it records validation outcomes and reasons, name leaks on attempt 1, and two more measures:
  - **Difficulty:** a guesser from a different model family (`qwen3.8-27b`) sees clues one at a time. It gets the same information a player has (decade and language) plus its own previous wrong guesses. Its guess is resolved to a TMDB id through search, as in the game, with an exact-title backstop.
  - **Support:** an LLM judge labels each clue/quote pair supported, partial or unsupported. This measures D11's known limit.
- **Output:** `docs/EVAL_REPORT.md` (committed) and the raw JSON in `backend/eval_runs/`, which is gitignored because it contains Wikipedia quotes.


## Frontend (M3, 2026-11-29)

### D27: A static Next.js export
- **Decision:** `output: "export"`. `next build` writes plain HTML/JS/CSS to `frontend/out/`, which Vercel's CDN serves. All logic lives in the FastAPI backend, and the browser calls it over HTTPS (`NEXT_PUBLIC_API_URL`, baked in at build time).
- **Why:** there are no Next.js server functions to cold-start or meter on Vercel Hobby, and nothing on the frontend can fail at runtime except the API calls, which are all handled. The trade-off is no server-side rendering per request, which a game behind a "Start" button doesn't need.

### D28: The game is an explicit Zustand state machine
- **Decision:** `lib/store.ts` holds the phases `setup → loading → playing → revealing → result`, plus `resting` and `error`. It's a vanilla Zustand store built by a factory with the API injected, so Vitest drives every transition with a fake backend and no React. Components only read state and call actions.
- **Server is the truth:** score, clue number and timer always come from the latest `RoundView`. The client never computes the score it shows after an action, and only *previews* "points if you guess now" with the same rules (`lib/format.ts`).
- **Double-click guard:** while a request is in flight (`pending`), guess, skip and time-up are ignored. Together with the server's `clue_number` check (D21), a double click can never count twice.

### D29: The client timer is display-only
- **Decision:** `CountdownRing` counts down to the server's `timer.deadline`, corrected by `offset = server_now − browser_now` measured on every response, so a wrong laptop clock doesn't matter. At 0 it waits the 2 s grace and then calls `GET /rounds/{id}`; the server records the auto-skip. If the server says the deadline hasn't passed yet (the browser clock ran ahead), the client asks again 1.5 s later. The ring never pauses, matching the server.
- **UI:** an SVG ring that turns red and pulses in the last 5 s. Screen readers hear "5 seconds left" and "Time's up" only, not every second.

### D30: Guessing in two steps (pick, then lock in)
- **Decision:** the autocomplete follows the WAI-ARIA combobox pattern (arrow keys, Enter, Escape, `aria-activedescendant`). Choosing a suggestion fills the box, and **Guess** (or Enter again) submits it.
- **Why:** there's only one guess per clue, so a stray tap on the wrong suggestion shouldn't burn it.
- **Search:** debounced at 250 ms. Each keystroke aborts the previous request (`AbortController`), and results remember which query they answer, so a slow old response can't overwrite a newer one.

### D31: Look and feel: original dark "cinema"
- **Decision:**
  - **Colours:** near-black `#060607`, one crimson accent `#ff3b47` (deliberately not any streaming brand's red), and gold for points.
  - **Type:** Bebas Neue for display and Inter for body text.
  - **Wordmark:** "SPOILER" crossed out by a redaction bar that slides away on hover.
  - **Atmosphere:** SVG film grain, a spotlight gradient, a vignette, and a slowly drifting wall of popular posters (fetched live from TMDB via `GET /posters`).
  - **Motion:** a blur-and-scale reveal for each clue, a shake on wrong guesses, a count-up score, and a spring-in poster on the result screen.
- **The poster wall is hidden during play.** Its films come from the same pool as the answer, so it could act as a hint. The result screen shows the answer's own poster, blurred, as the background.
- **Accessibility:** `<MotionConfig reducedMotion="user">` plus a CSS `prefers-reduced-motion` block switches off grain flicker, drift, shake and pulse. Focus rings are gold. The guess box keeps focus as clues advance, and `/` jumps to it. Feedback is announced through `aria-live`.

### D32: What the browser stores
- **localStorage:** the anonymous device token and the last filters.
- **sessionStorage:** the "seen" movie ids, sent as `exclude_tmdb_ids` (D19) and capped at 500, plus the session total. The total remembers which round ids it has already counted, so a re-render can't add a round twice.
- Every storage access is wrapped in try/catch, so the game works in private windows and with blocked storage, just without those conveniences.

### D33: Frontend tests
- **Vitest (20 tests):** state-machine transitions (start, wrong, skip, correct → result, time-up, time-up on clue 10, late guess → resync, quota → resting, network → error, double-click guard), score display, timer math including clock-offset correction, and the sessionStorage seen list (dedupe, cap, corrupt or blocked storage).
- **Playwright (1 flow × desktop + mobile):** start → skip → wrong guess → correct guess → result → next movie, against the real static build with every API call mocked through `page.route`. The build points at a fake host (`http://api.test`), so the test can never hit a real backend. It also checks the request bodies: the filters, `clue_number` on a guess, and the seen id sent with the next round.

---

## Bugs & surprises

### B1: The model "quoted" text that wasn't in the plot (pronoun → name)
- **Seen:** 3 Idiots, clue 1 evidence `"Rancho befriends fellow engineering students…"`. The plot says **"He** befriends…". The repair retry made the *same* mistake, because the error only said "not an exact quote".
- **Fix:** the error message now includes the closest real plot sentence, and the prompt says "do not swap pronouns for names". The next run passed on attempt 2.
- **Lesson:** errors fed back to an LLM should say *how* to fix the problem, not only *what* is wrong.

### B2: Ellipses inside quotes were the #1 failure
- **Seen:** in 4 of the first 6 live rounds, attempt 1 failed only on `evidence`, almost always quotes shortened with `...`. I Am Legend had 5 of them in a single reply.
- **Fix:** allow elided quotes under strict rules (D11), and also tell the model not to use "...". This saves a retry, which matters given the token budget (D9).

### B3: Rounds took 60+ seconds
- **Seen:** two demo rounds took 62–65 s even though Groq answers in about 3 s.
- **Cause:** the throttle estimates each call as `prompt_chars/4 + max_tokens`. With `max_tokens=3000`, an attempt plus a repair "needed" more than 8K tokens, so the throttle waited for the 60-second window. A later 64 s round was Groq's *real* per-minute limit, still used up by the previous run.
- **Fix:** measured real usage, set `max_tokens` from that (D9), and planned model routing for M2.

### B4: Clue 1 gave the movie away
- **Seen:** The Revenant, clue 1: "A frontiersman is left for dead after a bear mauls him." That's the most famous scene in the film.
- **Fix:** the prompt now has the model silently identify the 2–3 famous **hooks** first and keep them out of clues 1–6, with a good and a bad clue-1 example. The next run's clue 1 was "Someone watches a community being destroyed from the sidelines." The eval in M2 measures how well this works.

### B5: Flaky TMDB connections
- **Seen:** a 200 response with an empty body once, and repeated `ConnectError`s. About 1 in 3 new connections to TMDB's CDN over IPv6 failed from the dev machine, while reused connections were fine.
- **Fix:** retry on non-JSON bodies, 3 retries with longer backoff, and one shared `httpx.AsyncClient` per service so connections get reused.

### B6: The "closest sentence" hint suggested unrelated sentences
- **Seen (unit test):** character-level `SequenceMatcher` rated "quantum physics lecture" vs "A cat sleeps." above the 0.4 threshold.
- **Fix:** switched to word level, scoring the share of the quote's words found in order in the sentence, with a threshold of 0.5.

### B7: A rate-limit header that would have caused false "quota exhausted" errors (caught in review)
- **Seen while porting:** I first used `x-ratelimit-reset-requests` as a wait time. That header is about the *daily* request window, which is often hours, even when only the per-minute token limit was hit. Every short 429 would have looked like "quota exhausted".
- **Fix:** use `retry-after`, then `x-ratelimit-reset-tokens`, then exponential backoff. A test covers this.

### B8: The eval guesser repeated wrong guesses (inflated "never solved")
- **Seen:** in eval run 1, 10 of 24 rounds were "never solved", even when clue 10 named the lead actor. The raw log showed the guesser (`qwen3.8-27b`) returning the **same** wrong title clue after clue ("The Hunt for Red October" ×4 for Tomorrow Never Dies), even though the prompt listed it as already wrong.
- **Fix:** ask for 3 ranked guesses and use the best one not already ruled out, which is what a human would do.
- **Lesson:** check an eval's surprising numbers against the raw transcripts before trusting them. The metric was measuring a weakness in the eval harness, not in the clues.

### B9: The daily token cap is the real ceiling, and the free fallback saved the run
- **Seen:** about 20 movies into the eval (~20 minutes), `gpt-oss-120b` returned 429s asking for waits of 1,532 s and then 1,427 s. That's a rolling **daily** token limit, not the per-minute one. Capacity routing (D18) moved generation to `gpt-oss-20b`, which produced 16 of the 24 final clue sets, and the run finished.
- **Consequence:** at roughly 3.5–7K tokens per round, `gpt-oss-120b`'s free daily budget covers only a few dozen rounds a day. Prefetching spends from that budget even for rounds nobody plays. This is the first limit hit when scaling (interview guide, scaling section). Mitigations if needed: shorter plots, fewer reasoning tokens, prefetching only after the player's first guess, or caching clue sets per movie for a day (which the brief currently forbids).

### B10: Flaky TMDB connections cost 3 of 30 eval samples
- **Seen:** 3 movies were lost to `ConnectError` even with 3 retries (the dev machine's IPv6 path to TMDB's CDN; see B5).
- **Fix (eval):** retry the whole movie up to 3 times, with a 3-second pause between tries. In the deployed API, these errors already return a clear 502 `upstream_unavailable` error, which the frontend will show with a retry button.

### B11: Clue 10 was often a weak giveaway
- **Seen:** "The charismatic guide is played by an actor famed for romantic dramas…" (Fanaa). Tomorrow Never Dies' clue 10 didn't mention Bond or the actor.
- **Fix:** the prompt now says clue 10 must name the lead actor and the most iconic detail. The effect will be measured in the M4 eval re-run.

### B12: A prefetch made a live player wait 72 seconds
- **Seen (M3, real stack):** "Start" took 72 s. The log showed `gpt-oss-120b` at its daily cap (B9), so only `gpt-oss-20b` was usable. The previous round's **background prefetch** had just used most of 20b's 8K tokens/minute, and the live round plus its repair retry waited about 56 s for the window to reset. Worse, every round first spent a request on 120b just to be told "quota exhausted" again.
- **Fix:**
  1. The provider remembers each model's quota reset time and skips that model until then, with no request sent (`blocked_for`).
  2. Prefetches wait while any live round is generating, and start only when a free model has spare per-minute capacity (`RoundService.capacity`). Live players go first.
  3. After about 15 s, the loading screen says the free clue writer is busy and they're in a queue, instead of looking frozen.
- **Still true:** with one usable free model, two *new* players starting within the same minute can still wait up to a minute (measured: 6.4 s for the first, 64 s for the second). That's the free tier's real throughput, not a bug. It's the first item in the scaling notes.

### B13: The poster wall was rendered but invisible
- **Seen:** the backdrop images had loaded (36/36, opacity 0.5) but nothing showed.
- **Cause:** the backdrop used `z-index: -10` while `body` had its own background colour, and a body background paints *above* negative-z children of the root stacking context.
- **Fix:** backdrop at `z-0`, content at `relative z-10`.
- **Lesson:** "it's there in the DOM" isn't "it's on screen". Check computed styles and stacking, not just the network tab.

### B14: The React 19 lint rules caught two real issues
- **Seen:** `react-hooks/set-state-in-effect` flagged the autocomplete resetting results and loading state inside an effect. `react-hooks/purity` flagged `Date.now()` during render.
- **Fix:** results now store the query they answer, so `loading` and the "no matches" state are derived values instead of effect-driven state. The render-time `Date.now()` was removed.
- **Lesson:** the derived-state version is also simpler and fixes a race where a slow, older search response could briefly replace newer results.


### B15: The right answer was missing from autocomplete (found while playing locally)
- **Seen:** the answer was *Pink* (2016, Hindi), but typing "pink" never showed it. TMDB's relevance order put it 9th, behind *Pink Flamingos*, *The Pink Panther* and others, and we kept only TMDB's first 8 results.
- **Fix:** re-rank TMDB's full first page (20 results) in `TmdbClient.search`: exact title match first, then titles starting with the query, then movies the game can actually ask about (English/Hindi, 1990+), then most-voted. A trailing year ("pink 2016") also searches the bare title filtered to that year. The full text is still searched, so titles that end in a year (*Wonder Woman 1984*) keep working.
- **Lesson:** a short title that's also a common word is the hardest case for search. TMDB's order suits a general movie search but is wrong for a game where the answer comes from a known pool. Ranking by that pool fixes it at no cost.
- **Follow-up (user request):** the dropdown now shows all 20 results and loads the next 20 as you scroll, or arrow, near the bottom (`GET /search?q=&page=N`, returning `{results, page, has_more}`, capped at 10 pages). Only page 1 is re-ranked. TMDB can't re-rank across pages without fetching them all, and a movie that fits the game ranks near the top anyway. The client drops movies repeated across pages and ignores a late page if the player has typed something new.
