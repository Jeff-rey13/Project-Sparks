# Decisions

A short record of the main technical choices, newest concerns last. Each entry: the decision, why, and what was given up.

## D1. DuckDB as the only database
**Why:** one file, no server, fast analytical SQL over a few thousand rows, and pandas in and out with no glue code. Fits a project that must run on one laptop.
**Trade-off:** a single writer per file. Long LLM batch jobs (`app.cli process`) hold the lock, so the API must not run at the same time. Acceptable for a single-user tool; a multi-user version would move to Postgres.

## D2. Synthetic data with a hidden ground truth
**Why:** real noon reports are confidential, and real data has no answer key. Generating the data from a known physical model (cube law, weather term, fouling growth, a hull cleaning, injected errors) means every metric — validation recall, model error, fouling slope, cleaning date — can be scored against the truth.
**Trade-off:** results show the method works on data that behaves as assumed. See [LIMITATIONS.md](LIMITATIONS.md).

## D3. Code calculates; the LLM handles language
**Why:** a 4B-parameter local model is good at reading messy text and writing plain English, and unreliable at arithmetic. Every number shown in the UI comes from SQL or the analysis code. The LLM extracts fields (L1), labels remarks (L2), and writes text (L3–L6) around numbers it is given or fetches through tools.
**Enforcement:** the grounding guard checks every number in generated text against the numbers in the job's inputs and tool results; any unmatched number is flagged as a violation, shown in the UI, and counted in the evals.

## D4. A local model through Ollama, not a hosted API
**Why:** ship performance data is commercially sensitive; nothing leaves the machine with the default config. It also makes the project free to run and reproducible.
**Model:** `qwen3:4b-instruct` (non-thinking). The thinking variant `qwen3:4b` was tried first; it writes a long reasoning trace before each answer, which made structured jobs several times slower on this hardware. Thinking is still available as an option for L4.
**Trade-off:** slower and less capable than a frontier model. Measured speed on the author's laptop is in the README.

## D5. Source-span check for the email parser (L1)
**Why:** the main failure of LLM extraction is a plausible number that isn't in the email. Each extracted number must appear in the source text (allowing for formatting such as `13.5` vs `13,5`); a field that fails is marked uncertain and held for a human instead of being saved.

## D6. Tool calling instead of RAG over raw rows (L6)
**Why:** retrieving table rows by embedding similarity is a poor way to answer "what was the average excess on V03?". The assistant instead calls typed tools (`get_voyage_summary`, `get_findings`, `get_performance_trend`, `get_emissions`, `get_fouling_cost`, …) that run SQL and return exact figures. Retrieval (cosine similarity over `nomic-embed-text` embeddings) is used only for prose documents: the charter-party clauses and SOPs in `docs/knowledge/`.

## D7. Baseline fuel model: a cube-law Ridge fit on early clean days
**Why:** only 10–20 calm, clean days exist in the first month after drydock. Richer models overfit that sample; a two-feature cube-law regression with no intercept is physically motivated and stable. A gradient-boosting model on the raw features is fitted for comparison and reported, not used.
**Weather** is a fitted Beaufort added-resistance term, not a constant copied from the generator, so the analysis does not "know" the answer.

## D8. Hull-cleaning detection as a piecewise fit with port-call breakpoints
**Why:** a hull is cleaned in port, so candidate change points are port calls only. The best single downward step in excess fuel is chosen. Fouling rate is then a Theil–Sen slope within each segment, which is robust to the weather and operational outliers left in the data.

## D9. Every LLM output is cached by (job, model, prompt version, input hash)
**Why:** the dashboard must work fully when Ollama is off, demos must be instant, and evals must be cheap to re-run. Changing the prompt version or model naturally misses the cache.

## D10. Versioned YAML prompts and a regression gate
**Why:** prompt changes are code changes. Prompts live in `app/llm/prompts/<job>/v<N>.yaml`; the eval runner records the prompt version and model with every run, and `make eval` fails if a job's main metric drops more than 5 points below `app/evals/baseline.json`.

## D11. A regex parser as the L1 baseline
**Why:** an LLM parser is only worth its cost if it beats the obvious alternative. The regex baseline is evaluated on the same cases and shown next to the LLM on the Evals page.

## D12. Next.js App Router + TanStack Query, no global state library
**Why:** pages are mostly server data with light interaction; TanStack Query handles caching and refetch after upload/reset (`invalidateQueries`). Charts use Recharts with an accessible "View as table" toggle on each one.

## D13. Exports are generated by the API
**Why:** the CSV export of findings and the Markdown voyage summary (F9) are built server-side from the same queries the UI uses, so the downloaded numbers are exactly the numbers on screen, and CSV quoting is handled by Python's `csv` module rather than string joins in the browser.

## D14. CI uses a fake LLM; real-model evals run locally
**Why:** CI runners have no GPU and pulling a 2.5 GB model on every push is wasteful. With `NOONGUARD_FAKE_LLM=1` the provider returns fixed, deterministic responses (one tool call, then a short answer), which is enough for the Playwright smoke test to exercise streaming, tool display and "Show working". Accuracy is measured with the real model by `make eval`, and the result files in `services/api/app/evals/results/` are committed.

## D15. Code routes tools and checks verdicts; the model explains
**Why:** the first full eval showed the two multi-step jobs failing in predictable ways. In Ask (L6), 6 of 8 misses were the model refusing in-scope questions without calling any tool. In the investigator (L4), it blamed moderate weather or the engine for slow hull fouling, and once labelled a day "engine" while its own evidence said "decimal slip".
**Change:**
- `app/llm/router.py` picks the obvious tools from general maritime keywords (dates, voyage ids, errors/ROB, remarks, fouling, emissions, definitions and clauses) and runs them before the model's first turn. The model reads the results, can call more tools, and writes the answer. With no route, the model decides alone and may still refuse; scope is checked in code first.
- `investigate.rule_cause` puts a cause first when the computed evidence settles it: an error-status report → data error; a clean report in calm weather (BF ≤ 4) with no operational or weather remark → hull fouling. The model's own top cause is kept as `model_top_cause` and the rule's reason is shown.
**Guarding against teaching to the test:** router rules use general vocabulary and are unit-tested on separately written questions (`tests/test_router.py`); the L4 rules were checked against the generator's ground truth on every sea day of 20 seeds. This follows the project's rule — code decides what the numbers say; the LLM handles language.

## D16. Align with the Smart Maritime Council Standardised Vessel Dataset (SVD V2)
**Why:** the SVD (Smart Maritime Council, Version 2, May 2025) is the industry's common definition of noon-report and emissions data: 209 elements, each with an IMO data number, unit, format rules and an ISO 19848 path. Mapping to it means Sparks can read and write data that other maritime systems understand, instead of a private schema.
**What was done** (`services/api/app/standards/svd.py`):
- Each Sparks field is mapped to its SVD element (IMO number, name, unit, ISO 19848 path). The mapping is served at `GET /api/standards/svd` and shown on the Data page.
- `GET /api/export/svd.xml[?voyage=]` exports noon reports with event type EV16 (Noon – sea passage), operation type OP01/OP21, report type 1 (Noon data report), SVD position strings (`HHMMSS.SS,DDMM.MMMMM,N`), ISO 8601 UTC date-times, IMO0654 fuel codes and tank-to-wake CO₂ (IMO0885).
- CSV upload accepts SVD headers (`IMO0333` or `IMO0333 Speed over ground`) and SVD value formats, converting them to Sparks columns before validation.
**Choices and gaps:**
- The SVD documents do not include an XML schema (XSD). The export therefore mirrors the SVD XML Data Collection Template's columns — each `DataElement` carries its IMO number, ISO 19848 path, unit and name — rather than inventing a nested structure. If the receiving system publishes an XSD, a mapping from this flat form is mechanical.
- Sparks covers 16 of the 209 SVD elements plus 5 header/derived elements. Wave height, engine load and laden/ballast condition have no SVD V2 element and are exported under `SparksExtensions`.
- Report time: Sparks stores the report date only, so the SVD date-time is set to 12:00 UTC (see ASSUMPTIONS.md).
- The SVD spreadsheets are third-party documents and are kept out of the repository (`.gitignore`); obtain them from the Smart Maritime Network.

## D17. Headline eval scores come only from the shipped configuration
**Why:** the eval history also holds model comparisons (qwen3:1.7b), rejected prompt versions and 10-case quick checks. Showing "the newest run" as the headline meant a quick check could replace the full-dataset score.
**What was done:** `GET /api/evals/runs` marks each run `official` when it used the default model, the active prompt version and the full dataset (no `limit`). The Evals and About pages take the newest official run per job for the headline and label the others in the history as "comparison" or "quick check". Tested in `tests/test_api.py::test_official_run_rule`.

## D18. Interface: shadcn-glass-ui components with a teal sea theme
**Why:** the first interface looked generic, and a hand-rolled glass effect did not give the frosted look wanted. Sparks now uses a maintained glass component library, shadcn-glass-ui v2.11.2, themed teal to suit a maritime tool.
**What was done:**
- The library's components (card, button, input, badge, tabs, sheet, modal, skeleton, alert, animated background) are vendored as source under `apps/web/src/components/glass/`, with its Apache 2.0 licence and a README recording the tag, commit and every change. The npm package was not kept: its type declarations reference files it does not ship, so components were untyped.
- Sparks' `Panel`, `Button`, `Notice`, `Skeleton` and `StatusChip` in `components/ui.tsx` wrap the library components, so every page moved over without changing its API. Native textareas and selects use the library's input tokens (`.glass-field`).
- `styles/glass/sparks-sea.css` overrides only the library's documented theme tokens. Panels are denser than the library default (heavier frost, 28px blur) so figures stay sharp over the moving background. Chart lines use a separate `--chart-line` token (near-white on dark, ink on light) because teal marks on teal panels lacked contrast.
- The library theme follows the OS colour scheme: dark maps to its `glass` theme, light to `light`. A pre-paint script sets it to avoid a flash.
- Kept from Sparks: status and chart-series colours, visible focus outlines (the library's global outline reset was not copied), and solid fallbacks under `prefers-reduced-transparency`.

## D19. Product name: Sparks

- The product was renamed from NoonGuard to Sparks, after the nickname for a ship's radio officer, who sent every message to the shore. The mascot is Albie the albatross, the long-voyage seabird sailors saw as good luck. Logo files are in `docs/brand/`, and the badge is the app icon.
- Renamed: every user-facing mention, page titles, the assistant ("Ask Sparks"), export file names (`sparks-findings.csv`, `sparks-svd.xml`, `sparks-<voyage>.md`), the SVD export extension element (`SparksExtensions`), the API package name and the stored theme key.
- Kept on purpose, so existing setups keep working: the `NOONGUARD_*` environment variables, the default database file `noonguard.duckdb` and the Docker volume `noonguard-data`.
- The L6 prompt (`ask/v1`) now introduces the assistant as Sparks. Only the name changed; the committed L6 eval run used the old name.
