# Eval report: Spoiler Alert clue generation

Run: 2026-11-29 13:03 UTC · 20 min · seed 7 · clue writer `openai/gpt-oss-120b` (fallback `openai/gpt-oss-20b`) · guesser and judge `qwen/qwen3.8-27b`.
Movies sampled: **27** across 4 decades × Hindi/English. Usable (had a long-enough plot): **27**.

Reproduce: `cd backend && uv run spoiler-eval --n 30 --seed 7`. Raw output (with evidence quotes) is written to `backend/eval_runs/` and not committed.

> **Baseline run (M2).** Read sections 3 and 8 with care. After this run I found that the guesser kept repeating guesses it had been told were wrong (e.g. "Dil To Pagal Hai" four times for Kuch Kuch Hota Hai), which **inflates "never solved"**. Clue 10 was also often a weak giveaway. Both are fixed: the guesser now gives 3 ranked guesses and we use its best one not already ruled out, and clue 10 must name the lead actor plus the iconic detail. A re-run is planned for M4, when the free quota resets. In this run `gpt-oss-120b` hit its **daily** token cap after about 20 movies, so 16 of the 24 final clue sets came from the `gpt-oss-20b` fallback (DECISIONS_LOG B9).

## 1. Validation

| Outcome | Movies | Share of usable |
|---|---|---|
| Passed on first try | 9 | 33% |
| Passed after one repair retry | 15 | 56% |
| Rejected twice → another movie would be picked | 3 | 11% |

Skipped before generation: none (no Wikipedia plot, or plot under the minimum length).

Failure reasons on attempt 1 (movies affected, out of 18 that failed attempt 1):

| Code | Movies | Meaning |
|---|---|---|
| `evidence` | 14 | a quote wasn't found in the plot |
| `copy` | 4 | 6+ words copied from the plot |
| `title` | 2 | a title word in a clue |
| `bad_json` | 1 | unparseable reply |

Final clue sets with any violation: **0** (expected 0: the validator gates every round).

## 2. Name leaks

- Title word in a clue on attempt 1: **2/27** movies (7%).
- Actor name in clues 1–9 on attempt 1: **0/27** movies (0%).
- Leaks that reached players: **0**, because a set with a leak is repaired or discarded.

## 3. Difficulty ordering (guesser model)

Solved at clue 1–2 (**too easy**): **4/24** (17%)  
Solved at clue 3–8 (**good**): **6/24** (25%)  
Solved at clue 9–10 (late): 4/24 (17%)  
Never solved: 10/24 (42%)

Clue at which the guesser first got it right:

| Clue | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | never |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Movies | 3 | 1 | 0 | 1 | 2 | 0 | 2 | 1 | 1 | 3 | 10 |

| Language | Movies | First-try pass | Good (3–8) | Mean solve clue | Never solved |
|---|---|---|---|---|---|
| English | 11 | 45% | 27% | 5.4 | 36% |
| Hindi | 13 | 31% | 23% | 6.0 | 46% |

## 4. Do clues stay within their evidence? (LLM judge)

Of 240 clue/quote pairs: supported **44%**, partial **50%**, unsupported **6%**.

## 5. Cost and latency

- Generation time per movie (both attempts, incl. throttle waits): median **6.9s**, max 125.4s.
- Model that produced the final clues: {'openai/gpt-oss-20b': 16, 'openai/gpt-oss-120b': 8}.

## 6. Limits of this eval

- **Small sample** (≈30 movies, one run). Differences of a few percentage points are noise.
- **The guesser is an LLM, not a person.** It knows films from training data and may be better at Hollywood than an average player, and worse or better at Bollywood. Treat solve clues as relative, not absolute.
- **Title matching for the guesser** goes through TMDB search (± 1 year) plus an exact-title backstop, so a correct guess with an unusual spelling can be scored as wrong.
- **The support judge is also an LLM** and can be wrong in both directions; it is a rough signal for D11's known limit, not ground truth.

## 7. Per-movie results

| Movie | Lang | Status | Attempts | First-try failures | Solved at | Support (S/P/U) |
|---|---|---|---|---|---|---|
| My Name Is Khan (2010) | hi | ok | 2 | evidence, title | never | 3/7/0 |
| Jab Tak Hai Jaan (2012) | hi | ok | 2 | evidence, title | never | 7/3/0 |
| Pathaan (2023) | hi | ok | 2 | evidence | 2 | 0/5/5 |
| Dear Zindagi (2016) | hi | ok | 2 | evidence | never | 4/4/2 |
| 12th Fail (2023) | hi | ok | 1 | – | 7 | 5/5/0 |
| Cinderella (2015) | en | ok | 1 | – | 5 | 1/9/0 |
| Andaz Apna Apna (1994) | hi | ok | 2 | copy | 10 | 7/3/0 |
| The Game (1997) | en | ok | 2 | evidence | 10 | 10/0/0 |
| Groundhog Day (1993) | en | rejected | – | copy, evidence | – | – |
| Devdas (2002) | hi | ok | 2 | evidence | 7 | 8/1/1 |
| Spider-Man: No Way Home (2021) | en | ok | 1 | – | 9 | 7/3/0 |
| The Matrix Reloaded (2003) | en | ok | 2 | evidence | never | 0/10/0 |
| The Fantastic 4: First Steps (2025) | en | rejected | – | evidence | – | – |
| KILL (2024) | hi | ok | 1 | – | never | 1/9/0 |
| Tomorrow Never Dies (1997) | en | ok | 2 | evidence | never | 8/2/0 |
| Kal Ho Naa Ho (2003) | hi | ok | 1 | – | 10 | 0/9/1 |
| 28 Years Later (2025) | en | ok | 1 | – | never | 5/5/0 |
| The Nightmare Before Christmas (1993) | en | ok | 2 | evidence | 4 | 4/5/1 |
| Kuch Kuch Hota Hai (1998) | hi | ok | 1 | – | never | 5/5/0 |
| Pirates of the Caribbean: Dead Man's Chest (2006) | en | rejected | – | evidence | – | – |
| Kabhi Khushi Kabhie Gham (2001) | hi | ok | 2 | copy | 5 | 6/4/0 |
| Fanaa (2006) | hi | ok | 2 | evidence | never | 3/5/2 |
| Dilwale Dulhania Le Jayenge (1995) | hi | ok | 2 | copy | 1 | 5/3/2 |
| Iron Man (2008) | en | ok | 1 | – | 1 | 4/5/1 |
| Shutter Island (2010) | en | ok | 2 | evidence | 8 | 6/4/0 |
| A Quiet Place (2018) | en | ok | 1 | – | 1 | 1/9/0 |
| How the Grinch Stole Christmas (2000) | en | ok | 2 | bad_json | never | 6/4/0 |

## 8. Example clue sets

**12th Fail (2023)**: guesser solved at clue 7 · guesses: Bhool Bhulaiyaa 2 (2022), Chhichhore (2019), Bhool Bhulaiyaa 2 (2022), Gulmohar (2023), Gulmohar (2023), Bhool Bhulaiyaa 2 (2022), 12th Fail (2023) ✓

1. Someone relies on dishonest shortcuts to get through school.
2. A newly arrived officer clamps down on that dishonesty, shaking everyone up.
3. The young man asks how to follow a respectable career, and gets blunt advice.
4. He grows up in a law‑less, bandit‑ridden village where his father loses his job for standing up to corruption.
5. To keep the family afloat, he and his brother run a makeshift rickshaw service.
6. An offended local politician’s goons get his brother hauled off on bogus smuggling charges.
7. A veteran aspirant, after failing his final attempt, opens a tea stall called “Restart” to help others.
8. A misunderstanding makes a love interest think he studies aeronautical engineering.
9. He finally clears the toughest civil‑service interview by being brutally honest about his past.
10. Vikrant Massey’s character becomes an IPS officer, marries his love, and thanks the DSP who changed his life.

**Cinderella (2015)**: guesser solved at clue 5 · guesses: The Fault in Our Stars (2014), The Perks of Being a Wallflower (2012), Enchanted (2007), Into the Woods (2014), Cinderella (2015) ✓

1. A young woman is told to keep courage and kindness as her guiding stars.
2. Her life turns upside down when her stepfamily forces her to move into a cramped attic.
3. She takes a walk into the woods and meets a prince who is a palace apprentice.
4. The prince learns his father wants to host a grand ball and hopes for a princess to attend.
5. Ella disguises herself in a borrowed dress but the stepsisters tear it during the ball.
6. An old beggar woman, really a fairy godmother, turns a pumpkin into a carriage and gives Ella a blue gown and glass slippers.
7. At the palace, she loses one of the glass slippers as the clock strikes the final minute of magic.
8. The king blesses the prince to marry the mysterious girl who slipped her slipper at the ball.
9. The prince and his men try the slipper on every woman until they hear a song from the attic and release her.
10. The story ends with the prince, now king, marrying the kindhearted girl who won the slipper contest, and the stepfamily leaving forever.

**Pathaan (2023)**: guesser solved at clue 2 · guesses: Brahmastra (2022), Pathaan (2023) ✓

1. A spy keeps a promise to himself that he will never let his country suffer again.
2. They all think a government can fix things by just talking to each other.
3. The team meets in a jungle, not a boardroom, to plan a big operation.
4. A scientist gets a suitcase that could end the world, and the team has to stop a convoy of bad guys.
5. A former ally turns into a ruthless mastermind after losing his family to terrorists.
6. The spy is captured by a gang of ex‑intelligence officers who think he can still help them.
7. The mutated virus is hidden in a single orb that looks like a glowing pearl, and a doctor is forced to keep it secret.
8. The villain’s plan is to use a missile to kill everyone in a city, but the spy tricks him into dropping it on a plane instead.
9. A dramatic showdown happens in a mid‑air cabin, where the hero grabs the detonator and stops a global disaster.
10. The hero finally gets a new job heading a special unit, and a former officer is honored for bravery.

