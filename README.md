<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/sparks-logo-dark.svg">
  <img src="docs/brand/sparks-logo.svg" alt="Sparks" width="480">
</picture>

# Sparks

Sparks checks the daily noon reports that ships send to shore. It reads the emails, catches bad data, tracks fuel performance and emissions, and explains what it found in plain English. The language model runs locally on a laptop, and it isn't allowed to make up numbers. Code does the maths. The model only handles the words.

![The Sparks overview: a voyage strip of every noon report, the cost of hull fouling and data quality](docs/screenshots/overview.png)

## How this started

I was watching *Freightened*, a documentary about the shipping industry, and one question wouldn't leave me alone: how do these big beasts actually talk to the shore? Somebody on land needs to know where each ship is, how fast it's going and how much fuel it's burning. I wanted to know how that information gets off the ship, and what happens to it once it lands.

So I went looking. Before email there was the radio room. The radio officer tapped every message out in Morse, the position reports, the weather, the word from the owners, and crews called whoever held that job Sparks. I liked that a lot. One person whose whole job was getting the ship's news to land.

That question pulled me further into maritime tech, and it led me to noon reports. Once a day, around noon, the ship emails a short report: position, speed, distance run, fuel burned, fuel left on board, weather and a few remarks. It often arrives as free text in whatever format the ship likes to use.

The deeper I got, the more people I found leaning on those few lines. Charterers check speed and consumption against the charter party. Technical managers watch for hull fouling, the slow growth on the hull that pushes fuel use up week after week. Sustainability teams turn fuel into CO2 figures. All of it rests on reports that can contain typos, impossible values and gaps, and on someone checking them by hand.

I wanted to see if I could build the thing that does that checking. Each answer opened another question. How do you tell a bad report from a stormy day? How do you spot fouling hiding under weather noise? Can a small model on a laptop read a messy telex without inventing numbers? Chasing those one at a time is how this project came together.

It picked up a mascot along the way. Albie is an albatross. They can stay at sea for years and glide thousands of kilometres without landing, and sailors thought one following the ship meant good luck. That felt right for something meant to keep an eye on a ship across a whole voyage. He lives in the assistant: he flies in when you open it and flaps away while an answer is being worked out.

Real company noon reports aren't public, so the project comes with a generator that creates a realistic fictional ship, the *MV Straits Pioneer*, and keeps a hidden ground truth. That means every result below is scored against something real instead of eyeballed.

A ship I invented will always behave the way I told it to, though, so I wanted to try the same checks on real ships. Their noon reports are private, but their positions aren't. Every big ship broadcasts its position, speed and course over AIS every few seconds while it's under way, and the Danish Maritime Authority publishes what its stations receive. So Sparks also follows five real container ships through Danish waters for June 2026. It lays public model weather along their tracks and asks the question a charterer would: did the ship keep its warranted speed in good weather? The ships are known only by codes such as SHIP-C. Their names and the raw data stay on my machine.

## What it does

- Reads ship emails in four styles (telex, key-value, narrative and table) into structured reports with a local LLM. It highlights where each number came from in the original text.
- Checks every report against seven rules: speed against distance, fuel-on-board reconciliation, missing and impossible values, and duplicates. For each problem it drafts a polite query to the master.
- Models fuel performance in code: a clean-hull baseline, weather correction, a fouling trend, automatic hull-cleaning detection and anomaly detection.
- Tracks emissions: CO2 per day and per voyage, plus an indicative carbon intensity (AER).
- Follows real ships. It turns public AIS positions into hourly tracks and passages, adds wind, waves and currents from Open-Meteo, and checks each passage against the sample charter-party speed clause. It says when a verdict depends on which weather model you believe, and it drafts a claim memo from the result.
- Checks the weather in a noon report against model weather at the reported position, and gives wind, waves and current for any sea area or port, now or on a past day.
- Answers questions like "Did V03 meet the charter-party warranty?" or "What if the warranty for SHIP-C were 14 knots?" by calling typed tools over the data and searching the charter-party and SOP documents. It shows its working and its sources.
- Investigates anomalies step by step, and writes voyage and weekly reports from computed figures.
- Follows the industry data standard. Fields map to the Smart Maritime Council Standardised Vessel Dataset (SVD V2), uploads accept SVD headers, and reports export as SVD XML.
- Tests itself. Every LLM job has an evaluation set and a regression gate, and the results are on the Evals page.

The rule behind all of it: code calculates, the LLM handles language. Every number in generated text is checked against the numbers the job was given, and anything that doesn't match gets flagged.

![Architecture](docs/architecture.svg)

## A look around

Every screenshot here is the real app running on the sample ship, with `qwen3:4b-instruct` doing the reading and answering on my laptop.

The inbox is where it begins. On the left is the noon report as the ship sent it, a telex full of abbreviations. On the right is what the local model pulled out of it. Hover a field and the matching words light up in the email, so you can check where every number came from.

![Inbox: a raw telex noon report next to the fields the local model extracted](docs/screenshots/inbox.png)

Performance is where the maths lives. It shows how much fuel the ship should have burned against what it did burn, the fouling trend creeping up, and the day the hull cleaning was detected.

![Performance: the baseline fuel model, the fouling trend and the detected hull cleaning](docs/screenshots/performance.png)

Then there's Albie. Ask a question and he goes and looks it up. Every number in this answer came from a tool call, and "Show working" opens up exactly which ones.

![Ask Sparks: Albie answering how much hull fouling has cost since the last cleaning](docs/screenshots/assistant.png)

Every report, with its checks, sits in one table you can filter and export. Each report can also have its weather checked: Sparks compares the Beaufort force and wave height the ship reported with what the weather models say for that place and day. The Evals page keeps the model honest, with the latest score for each job against its target.

![Reports: every noon report with its validation results](docs/screenshots/reports.png)

![Evals: scores for each LLM job against its target](docs/screenshots/evals.png)

The Real ships page is the part built on real data. Each ship gets its June track on a map of the coast, its hourly speed against the warranty with the good-weather days shaded, and a table of passages with the verdict for each one. A button drafts a claim memo, and the memo shows the checks it passed before you read it.

## What I had to figure out along the way

Every question turned into something I had to learn properly. This is roughly the trail, and where each part lives in the repo.

| The question | What I built to answer it |
|---|---|
| How do you turn a messy ship email into clean data? | A pipeline from email to structured record to validation to analysis, stored in DuckDB. The LLM email parser is measured against a hand-written regex baseline, so I'd know if the model was actually earning its place. |
| What does the data look like before I trust it? | Exploratory analysis in `notebooks/01_eda.ipynb` and `notebooks/02_baseline_model.ipynb`. |
| How much fuel *should* the ship burn? | A Ridge regression on speed cubed for the clean-hull baseline, checked against gradient boosting and scored on held-out days. |
| Is the hull getting dirty, and when was it cleaned? | A Theil-Sen fouling trend, piecewise detection of the cleaning date, and what fouling cost in fuel, money and CO2. |
| How much is the ship emitting? | CO2 per day and per voyage, and an indicative AER. |
| Which days are genuinely strange? | An Isolation Forest for anomalies, and an investigator job that weighs the evidence and explains the most likely cause. |
| Can a small local model do real work here? | Seven LLM jobs, each replacing one manual step: reading emails, interpreting remarks, drafting queries to the master, investigating anomalies, writing voyage and weekly reports, answering questions, and drafting claim memos. |
| How do I stop it making things up? | A grounding guard that compares every number in generated text with the numbers the job was given, plus typed tools so the model looks data up instead of guessing. |
| How do I know a change made it better and not worse? | Versioned YAML prompts in `services/api/app/llm/prompts/`, an evaluation set per job built from the generator's ground truth, and a regression gate: `make eval` fails if a job drops more than 5 points below `app/evals/baseline.json`. I also compared two models and two prompt versions (results below). |
| Who stays in charge? | A person. Nothing is sent automatically, uncertain fields are flagged, and the known gaps are written down in `docs/LIMITATIONS.md`. |
| Does any of this hold up on real ships? | Real AIS from the Danish Maritime Authority, cleaned into hourly tracks and passages (`services/api/app/realdata/`), with Open-Meteo wind, waves and currents along each track, a check that the AIS clocks really are UTC, and the Clause 29 good-weather speed assessment. Every verdict is tested against a second weather model and against speed through the water. |
| How do I know the real-ship classification is right? |  sample of 193 hours that I labelled by hand from evidence the classifier never reads: the navigational status each ship broadcast, its raw positions, the coastline, and observations from Danish Meteorological Institute weather stations. The classifier is scored against those labels (`make ais-label`). |
| How does the industry describe this data? | The SVD V2 mapping, SVD uploads and SVD XML export. |
| How do I make it readable for someone who isn't me? | A Next.js dashboard with a voyage strip, performance and emissions views, and an About page that walks through the whole story. The look is frosted glass over a slow teal sea, and it took a few rounds to get right: the panels had to be frosted heavily enough that the numbers stay sharp, and the chart lines had to be near-white, because teal lines on teal glass disappear. |
| How do I keep it from breaking? | pytest, Vitest and Playwright tests (the browser tests get their own database and port so they never touch my working copy), ruff and mypy, GitHub Actions CI, Docker Compose, and the reasoning behind each choice in `docs/DECISIONS.md` and `docs/ASSUMPTIONS.md`. |

## Results

Everything in this section is measured by the code in this repo. Apart from the real-ship results at the end, it's on the synthetic sample data (seed 42).

| Metric | Target | Result |
|---|---|---|
| Validation recall and precision against injected errors | at least 95% and 90% | 100% and 100% (also 120 of 120 errors across 20 random seeds) |
| Baseline fuel model error, MAPE on clean holdout days | at most 5% | 2.21% (gradient boosting for comparison: 3.03%) |
| Fouling slope error against ground truth | within 25% | 1.24 vs 1.35 %/month, so 8% low; within 25% on 15 of 20 seeds |
| Hull-cleaning date detection | n/a | exact on seed 42; detected on 20 of 20 seeds |

### LLM evaluation

Each LLM job has its own evaluation set, scored by `make eval JOB=all` with `qwen3:4b-instruct` and the active prompt for each job (v1, except Ask Sparks, which is on v2). Results are saved in `services/api/app/evals/results/` and shown on the Evals page.

| Job | Cases | Main metric | Target | Result | Notes |
|---|---|---|---|---|---|
| L1 Email parser | 60 | numeric field accuracy | at least 95% | 99.6%, met | regex written for telex only: 100% on telex, 25.2% across all four styles; 0 source-span failures; positions and dates 100% |
| L2 Remarks interpreter | 100 | macro F1 | at least 0.85 | 0.956, met | exact label match 96%; hours within 1 h: 79% |
| L3 Query drafter | 20 | findings covered | 100% | 100%, met | 0 grounding violations |
| L4 Anomaly investigator | 15 | top-1 cause accuracy | at least 75% | 100%, met | model alone: 73.3%; evidence rules added (see below); 2 grounding violations flagged |
| L5 Report writer | 9 | required facts present | 100% | 100%, met | 0 grounding violations; length within limit on 44% |
| L6 Ask Sparks | 37 | tool selection accuracy | at least 90% | 100%, met | model alone: 78.4% (v1); numeric accuracy 95%; refusals correct 100%; 0 grounding violations; median 3.9 s per answer |
| L7 Claim memo | 8 | memos passing every check | 100% | 100%, met | all 8 on the first draft; the checks cover the verdict line, every passage and its speed, objections from the data and grounding; the memos for the five real ships pass too |

**L4 and L6 missed their targets at first.** The first run scored 73.3% and 78.4%, and the failures followed a pattern. In L6 the model refused 6 in-scope questions without calling a single tool. In L4 it blamed weather or the engine for slow hull fouling, and once ignored its own "decimal slip" evidence. The fix follows the project's rule that code decides and the LLM explains. A keyword tool router runs the obvious tools before the model answers, and it's unit-tested on questions written separately from the eval set. Evidence rules rank the cause when the computed data already settles it, and those rules were checked against ground truth on every sea day across 20 seeds. When a rule overrides the model, the model's own choice is still kept and shown. Details are in [DECISIONS.md](docs/DECISIONS.md) (D15).

**Model comparison (L2, prompt v1, same 100 remarks):** `qwen3:1.7b` scored a macro F1 of 0.986 against 0.956 for `qwen3:4b-instruct`. For short classification the smaller model does as well or better, which makes a case for routing light jobs to it.

**Prompt comparison (L2, `qwen3:4b-instruct`):** v2 added explicit duration rules and two more examples. It scored 0.950 against 0.956 for v1 and didn't improve hours accuracy (79% for both). So v1 stays active, and v2 is kept as `prompts/remarks/rejected-v2.yaml`.

### Real ships (June 2026)

Five container ships, 30 days of AIS in Danish waters, assessed against the sample clause: 13.5 kn laden with 0.5 kn tolerance, in good weather of Beaufort 4 or less and waves of 1.25 m or less, over 24 hours.

| What | Result |
|---|---|
| Good-weather days found | 13 |
| Passages assessed | 13, all meeting the warranty |
| Closest call | SHIP-C passage 4 at 13.15 kn against the 13.0 kn threshold. With the second weather model it has no good-weather day, so it's flagged as not robust. |
| Control ship | SHIP-D was picked because it steams slowly all month, so no claim should come out of it. All five of its passages are left out as likely slow steaming (median speeds 7.8 to 10.8 kn). |

A 13.5 kn warranty is slow for container ships, so for each passage Sparks also gives the lowest warranty at which a claim would have started.

The hour classification behind those results, scored against the independent labels:

| Check | Hours | Result |
|---|---|---|
| Under way or not | 138 | 99.3% agreement |
| Good-weather wind against DMI station observations | 41 | 80.5% agreement; Beaufort within one force in 92.7% |
| Strait boxes against channel width | 30 | median width 27 km, which matches the Belts and the Sound, but 12 of the 30 hours have open water within 40 km on one side, so the boxes reach past the straits |

Wave height has no independent source here, so it isn't checked. The details are in [DECISIONS.md](docs/DECISIONS.md) (D25 to D29).

## Data standard

Sparks follows the Smart Maritime Council *Standardised Vessel Dataset for Noon Reports and Emissions Reporting*, Version 2 (May 2025):

- Each field maps to its SVD element: IMO data number, unit and ISO 19848 path. See `GET /api/standards/svd`, or the table on the Data page.
- CSV uploads can use SVD headers such as `IMO0333` and SVD value formats: positions like `120000.00,1522.20000,S`, ISO 8601 UTC date-times and IMO0654 fuel codes.
- `GET /api/export/svd.xml?voyage=V01` (or **SVD XML** on the Reports page) exports noon reports as SVD data elements, with event type EV16, report type 1 and tank-to-wake CO2.

Sparks covers 16 of the 209 SVD elements. Coverage, gaps and the assumptions behind the export are in [DECISIONS.md](docs/DECISIONS.md) (D16) and [LIMITATIONS.md](docs/LIMITATIONS.md). The SVD spreadsheets aren't redistributed here; you can get them from the Smart Maritime Network.

## Quick start

Requirements: Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22 with pnpm, [Ollama](https://ollama.com) and GNU make.

```sh
make install       # API (uv) and web (pnpm) dependencies
make llm-setup     # pull qwen3:4b-instruct + nomic-embed-text, warm up, print speed
make seed          # generate the sample ship, voyages, reports and emails
make process       # optional: run the email parser and remarks interpreter over all samples (fills the cache)
make dev           # API on :8000, web on :3000
```

Open http://localhost:3000. The dashboard works without Ollama; the LLM features then tell you how to start it.

The settings still start with `NOONGUARD_`, from before the rename. I left them alone so existing setups and data folders keep working.

Other commands: `make test` (backend), `make test-web` (frontend), `make eval JOB=all` (LLM evals with the regression gate), `make metrics` and `make lint`. Copy `.env.example` to `.env` to change the model or the Ollama host. `docker compose up` runs the web app and API in containers, while Ollama always runs natively.

The Real ships page needs AIS data that isn't in the repo. To build it:

```sh
make ais-fetch START=2026-06-01 END=2026-06-30   # daily AIS files from the Danish Maritime Authority
make ais-shortlist                                # rank ships by continuous steaming
make ais-build MMSI="..."                         # hourly tracks and passages for the ships you pick from the shortlist
make ais-weather SHIPS="SHIP-A SHIP-K"            # wind, waves and currents along the tracks
make ais-assess SHIPS="SHIP-A SHIP-K"             # Clause 29 assessment
make ais-label                                    # score the hour classification against independent labels
```

Everything lands in `data/real/`, which git ignores.

## Hardware and speed

I developed and measured everything on a laptop with 32 GB of RAM and an NVIDIA RTX 4060 Laptop GPU (8 GB VRAM). `qwen3:4b-instruct` generates about 71 tokens per second once warm (measured by `make llm-setup`). A CPU-only machine will be several times slower. Every LLM result is cached, though, so the dashboard stays quick either way.

## Tech stack

- API: Python 3.12, FastAPI, Pydantic v2, DuckDB, pandas, scikit-learn, SciPy, httpx and Server-Sent Events.
- LLM: Ollama with `qwen3:4b-instruct` and `nomic-embed-text`, JSON-schema structured output, tool calling, versioned YAML prompts, a response cache and the grounding guard.
- Web: Next.js (App Router), React, TypeScript, Tailwind CSS, TanStack Query and Table, Recharts, Radix UI, and glass components from shadcn-glass-ui (vendored, see `apps/web/src/components/glass/README.md`).
- Data: AIS from the Danish Maritime Authority, weather from Open-Meteo (CC BY 4.0), station observations from DMI open data, and the coastline from Natural Earth (public domain).
- Quality: pytest, Vitest with Testing Library, a Playwright smoke test with a fake LLM, ruff, mypy, ESLint and GitHub Actions.

## Repository

```
apps/web/            Next.js frontend
services/api/app/    data generator, pipeline, analysis, llm (jobs, tools, prompts), evals, realdata (AIS, weather, Clause 29, sea conditions, labels)
notebooks/           01_eda, 02_baseline_model
docs/                DECISIONS, ASSUMPTIONS, LIMITATIONS, architecture, knowledge/ (sample documents)
docs/brand/          the Sparks logo and Albie
docs/screenshots/    the pictures in this README
```

## Limitations

The sample ship is synthetic. The real ships cover one month in Danish waters, with model weather instead of observations at the ship, rough boxes for the straits, and slow steaming inferred from speed because the charterers' orders aren't public. Open-Meteo's free tier is for non-commercial use. The carbon intensity is indicative, not an official CII rating. A 4B local model makes mistakes, which is exactly why every output is checked, flagged when it's uncertain, and left for a person to approve. Sparks never sends anything on its own. The details are in [docs/LIMITATIONS.md](docs/LIMITATIONS.md), the design choices in [docs/DECISIONS.md](docs/DECISIONS.md), and the generator's physics in [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md).
