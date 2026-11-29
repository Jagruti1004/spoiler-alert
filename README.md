# Spoiler Alert 🎬

Guess the movie from 10 AI-written clues: "movies explained badly", but always true to the plot.

> Work in progress (M3 of 4). The full README (GIF, architecture, eval numbers) lands in M4.

## Run the backend

Needs [uv](https://docs.astral.sh/uv/) and a local Postgres 16.

```bash
cd backend
cp .env.example .env          # add GROQ_API_KEY, TMDB_API_KEY, DATABASE_URL
createdb spoiler_alert && createdb spoiler_alert_test
uv sync
uv run alembic upgrade head   # create the game tables
uv run pytest -q              # offline tests (API tests use spoiler_alert_test)
uv run uvicorn app.main:app --reload --port 8000
```

Try it:

```bash
T=my-device-token-1234567890
curl -s -X POST localhost:8000/rounds -H "x-player-token: $T" -H 'content-type: application/json' \
     -d '{"decades":["2000s","2010s"],"language":"both","exclude_tmdb_ids":[]}'
curl -s -X POST localhost:8000/rounds/<id>/skip  -H "x-player-token: $T" -H 'content-type: application/json' -d '{"clue_number":1}'
curl -s -X POST localhost:8000/rounds/<id>/guess -H "x-player-token: $T" -H 'content-type: application/json' -d '{"tmdb_id":20453,"clue_number":2}'
curl -s "localhost:8000/search?q=idiots" -H "x-player-token: $T"
curl -s localhost:8000/rounds/<id>/result -H "x-player-token: $T"   # after the round ends
```

Interactive API docs: http://localhost:8000/docs

Other tools:

```bash
uv run spoiler-demo --decades 1990s --language hi --evidence   # one round in the terminal
uv run spoiler-eval --n 30                                     # offline eval -> docs/EVAL_REPORT.md
```

## Run the frontend

Needs Node 22.

```bash
cd frontend
cp .env.example .env.local     # NEXT_PUBLIC_API_URL=http://localhost:8000
npm install
npm run dev                    # http://localhost:3000 (the backend allows this origin by default)
npm test                       # Vitest: state machine, scoring display, timer math, storage
npm run e2e                    # Playwright: full round against a mocked API (rebuilds out/)
```

If port 3000 is taken, run `npm run dev -- -p 3100` and start the backend with
`CORS_ORIGINS='["http://localhost:3100"]'`.

## Credits

- Movie data and posters: [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is not endorsed or certified by TMDB.
- Plot summaries used to ground the clues: [Wikipedia](https://en.wikipedia.org/), CC BY-SA 4.0.

Non-commercial portfolio project.
