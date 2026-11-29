import { expect, test, type Page, type Route } from "@playwright/test";

// start -> skip -> wrong guess -> correct guess -> result, with every API call mocked.
const API = "http://api.test";
const ANSWER = { tmdb_id: 42, title: "The Keeper of Storms", year: 2011, poster: null };
const WRONG = { tmdb_id: 7, title: "Storm Chasers", year: 2009, poster: null };
const CLUES = Array.from({ length: 10 }, (_, i) => `Mock clue number ${i + 1}, explained badly.`);

function round(clue: number, events: string[], state = "active", score = 10) {
  const now = new Date();
  return {
    id: "round-1",
    state,
    clue_number: clue,
    clues: CLUES.slice(0, clue),
    score,
    events,
    timer: { deadline: state === "active" ? new Date(now.getTime() + 30_000).toISOString() : null, server_now: now.toISOString(), seconds_per_clue: 30 },
  };
}

async function mockApi(page: Page) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  await page.route(`${API}/**`, async (route: Route) => {
    const req = route.request();
    const url = new URL(req.url());
    const body = req.postDataJSON?.() ?? null;
    calls.push({ method: req.method(), path: url.pathname, body });
    const json = (data: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });

    if (url.pathname === "/health") return json({ status: "ok" });
    if (url.pathname === "/posters") return json({ posters: [] });
    if (url.pathname === "/search") {
      if (url.searchParams.get("q") === "pink") {
        // 20 per page: page 1 has a repeat on page 2 (server re-ranks page 1), 3 pages total
        const n = Number(url.searchParams.get("page"));
        const ids = Array.from({ length: 20 }, (_, i) => (n - 1) * 20 + i + 1);
        if (n === 2) ids[0] = 1;
        return json({ results: ids.map((id) => ({ tmdb_id: 1000 + id, title: `Pink ${id}`, year: 2000, poster: null })), page: n, has_more: n < 3 });
      }
      return json({ results: [WRONG, ANSWER], page: 1, has_more: false });
    }
    if (url.pathname === "/rounds" && req.method() === "POST") return json(round(1, []));
    if (url.pathname === "/rounds/round-1/skip") return json({ round: round(2, ["skip"], "active", 9.5), correct: null });
    if (url.pathname === "/rounds/round-1/guess") {
      const { tmdb_id } = body as { tmdb_id: number };
      if (tmdb_id === ANSWER.tmdb_id) return json({ round: round(3, ["skip", "wrong", "correct"], "won", 8.5), correct: true });
      return json({ round: round(3, ["skip", "wrong"], "active", 8.5), correct: false });
    }
    if (url.pathname === "/rounds/round-1/result") {
      return json({
        round: round(3, ["skip", "wrong", "correct"], "won", 8.5),
        answer: ANSWER,
        clues: CLUES.map((text, i) => ({ number: i + 1, text, evidence_excerpt: `evidence ${i + 1}` })),
        share_line: "🎬 Spoiler Alert — got it on clue 3 ⏭️❌✅ · 8.5 pts",
        source: { title: "The Keeper of Storms", url: "https://en.wikipedia.org/wiki/The_Keeper_of_Storms", license: "CC BY-SA 4.0" },
      });
    }
    return json({ error: { code: "not_mocked", message: url.pathname } }, 500);
  });
  return calls;
}

async function pickAndGuess(page: Page, typed: string, option: RegExp) {
  const box = page.getByRole("combobox", { name: "Guess the movie" });
  await box.fill(typed);
  await page.getByRole("option", { name: option }).click();
  await page.getByRole("button", { name: /^Guess/ }).click();
}

test("start → skip → wrong guess → correct guess → result", async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto("/");

  await expect(page.getByRole("heading", { name: /spoiler alert/i })).toBeVisible();
  await page.getByRole("button", { name: "1990s" }).click(); // add a decade
  await page.getByRole("radio", { name: "Hindi" }).click();
  await page.getByRole("button", { name: /start/i }).click();

  await expect(page.getByText(CLUES[0])).toBeVisible();
  await expect(page.getByText(/Clue\s*1\s*\/\s*10/)).toBeVisible();
  await expect(page.getByRole("timer").first()).toBeVisible();
  const create = calls.find((c) => c.path === "/rounds");
  expect(create?.body).toEqual({ decades: ["1990s", "2000s", "2010s"], language: "hi", exclude_tmdb_ids: [] });

  // skip
  await page.getByRole("button", { name: /skip/i }).click();
  await expect(page.getByText(CLUES[1])).toBeVisible();
  await expect(page.getByLabel("9.5 points available")).toBeVisible();

  // wrong guess (one guess per clue: sends the clue number the player was looking at)
  await pickAndGuess(page, "storm", /Storm Chasers/);
  await expect(page.getByText(CLUES[2])).toBeVisible();
  await expect(page.getByText(/“Storm Chasers”/)).toBeVisible();
  expect(calls.find((c) => c.path.endsWith("/guess"))?.body).toEqual({ tmdb_id: 7, clue_number: 2 });

  // correct guess -> result
  await pickAndGuess(page, "keeper", /The Keeper of Storms/);
  await expect(page.getByRole("heading", { name: "The Keeper of Storms" })).toBeVisible();
  await expect(page.getByText(/Got it on clue 3/i)).toBeVisible();
  await expect(page.getByText("⏭️❌✅")).toBeVisible();
  await expect(page.getByText(CLUES[9])).toBeVisible(); // full breakdown
  await expect(page.getByText(/not endorsed or certified by TMDB/)).toBeVisible();

  // the movie is now in this session's "seen" list and is sent with the next round
  await page.getByRole("button", { name: /next movie/i }).click();
  await expect(page.getByText(CLUES[0])).toBeVisible();
  const second = calls.filter((c) => c.path === "/rounds").at(-1);
  expect((second?.body as { exclude_tmdb_ids: number[] }).exclude_tmdb_ids).toEqual([42]);
});

test("guess list shows 20 results and loads more on scroll", async ({ page }) => {
  const calls = await mockApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: /start/i }).click();
  await expect(page.getByText(CLUES[0])).toBeVisible();

  await page.getByRole("combobox", { name: "Guess the movie" }).fill("pink");
  const options = page.getByRole("option");
  await expect(options).toHaveCount(20);

  const list = page.getByRole("listbox", { name: "Matching movies" });
  await list.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect(options).toHaveCount(39); // page 2's repeat of "Pink 1" is dropped
  await list.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect(options).toHaveCount(59);
  await list.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await expect(page.getByRole("option", { name: /Pink 60/ })).toBeVisible();

  const pages = calls.filter((c) => c.path === "/search").length;
  expect(pages).toBe(3); // stops at has_more: false
});
