# Spoiler Alert 🎬

Guess the movie from 10 AI-written clues: "movies explained badly", but always true to the plot.

> Work in progress (M1 of 4). The full README (GIF, architecture, eval numbers) lands in M4.

## Run the backend (M1)

```bash
cd backend
cp .env.example .env          # add GROQ_API_KEY and TMDB_API_KEY
uv sync
uv run pytest -q              # offline tests, no keys needed
uv run spoiler-demo --decades 2000s 2010s --language both --evidence
uv run spoiler-demo --tmdb-id 20453 --evidence        # a specific movie
```

## Credits

- Movie data and posters: [TMDB](https://www.themoviedb.org/). This product uses the TMDB API but is not endorsed or certified by TMDB.
- Plot summaries used to ground the clues: [Wikipedia](https://en.wikipedia.org/), CC BY-SA 4.0.

Non-commercial portfolio project.
