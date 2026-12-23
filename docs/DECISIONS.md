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

## D20. Real-ship track: scope

- Sparks adds a second track next to the synthetic sample ship: real vessels from public AIS data, judged against a speed warranty in good weather.
- Speed only. AIS reports position, speed over ground, course and draught, but nothing about fuel, so the consumption half of a performance claim is not assessed. Every output says so.
- Danish waters only. The archive covers ships within reach of Danish shore stations, so passages are stretches through the Skagerrak, Kattegat, the Danish straits and the western Baltic, not ocean crossings.
- The warranty is a stated what-if. The sample charter party in `docs/knowledge/` (Clause 29: 13.5 kn laden, 14.0 kn ballast, good weather up to Beaufort 4 and 1.25 m significant wave height, 24 continuous hours, "about" = 0.5 kn) is applied to the real ships as a hypothetical contract. It is not their actual charter.
- The real-ship code lives in `services/api/app/realdata/` and its data in its own DuckDB file (D23), apart from the sample ship.

## D21. Real-ship data sources and their terms

- AIS: the Danish Maritime Authority's historical archive at `http://aisdata.ais.dk` (linked from the authority's AIS data page). Daily files `aisdk-YYYY-MM-DD.zip` run from 27 February 2025; older data is in monthly files back to 2006. A day is about 0.6 GB zipped and 3.7 GB unzipped. The authority states the historical data is free. Its AIS data policy grants access under the Danish act on the re-use of public sector information, gives no guarantee of correctness, and forbids combining the data in a way that makes persons identifiable.
- Timestamps are taken as UTC. The archive's README says only "timestamp from the AIS base station"; this is checked against the weather data in Phase 2.
- Weather (Phase 2): Open-Meteo. Wind from the historical weather API (`archive-api.open-meteo.com/v1/archive`, ERA5 at 0.25°, `wind_speed_10m` in knots) and wave height from the marine API (`marine-api.open-meteo.com/v1/marine`, `wave_height`; the long historical record is ERA5-Ocean at 0.5°). The free tier is for non-commercial use only, under CC BY 4.0, with limits of 10,000 calls a day, 5,000 an hour and 600 a minute. Commercial use of Sparks would need a paid Open-Meteo plan or ERA5 taken directly from Copernicus.
- Attribution, wherever results are shown: "AIS data: Danish Maritime Authority. Weather data: Open-Meteo.com (CC BY 4.0), generated using Copernicus Climate Change Service information."

## D22. Real ships stay anonymous, and real data stays local

- In the app, the docs and the repository, real ships are called SHIP-A, SHIP-B and so on. The link from code to MMSI, IMO number and name is kept only in `<data>/real/ships.json`.
- Raw AIS files, the extracted Parquet files, the real-ship database and the shortlist all live under the data folder, which is never committed. Tests use small made-up AIS files with fake MMSI numbers, so CI never downloads real data.
- Why: a performance assessment against a named real ship reads as an accusation, the warranty is hypothetical (D20), and the authority's terms rule out combining AIS with other data to identify persons.

## D23. Real-ship processing choices

- Each day is downloaded, cut down and deleted: cargo ships of at least 100 m are kept as two Parquet files per day (`static/` for identity and size, `positions/` for reports), about 20 MB instead of 3.7 GB. Duplicates are removed, and AIS "not available" values (latitude 91, longitude 181, speed 102.3) become missing.
- Most AIS rows carry no ship type or length; those come in separate static messages. A ship's identity is resolved per day first, and its positions are kept by MMSI.
- Real-ship tables live in `<data>/real/real.duckdb`, so resetting the sample database on the Data page cannot touch them.
- The thresholds below are processing choices, not maritime standards, and are constants in `app/realdata/hourly.py`:

| Choice | Value |
|---|---|
| An hour is complete if no gap inside it exceeds | 30 min |
| A report is an isolated spike if reaching and leaving it both imply more than | 40 kn and 2 × reported speed |
| Stopped / steaming hour (median speed over ground) | below 1 kn / 5 kn or more |
| Passages split at a stop of at least | 3 hours |
| Passages split at a coverage gap of at least | 6 hours |
| Passages kept if they hold at least | 6 steaming hours |

- Every hour in a ship's range gets a row, so missing data shows as explicit gap hours instead of being skipped. The distance along the track in each hour is kept next to the reported speed as a cross-check.

## D24. Choosing the real ships

- AIS ship type "Cargo" covers bulk carriers, container ships and general cargo alike, so the type is confirmed by hand from the IMO number in a public ship register before a ship is chosen.
- The shortlist keeps cargo ships from 140 m to 240 m (the range of bulk carriers and container feeders of interest) and ranks them by the number of unbroken steaming runs of 24 hours or more, then by their longest run. Clause 29.1 only counts 24 continuous hours, so a ship without such runs cannot be assessed.
- June 2026 is the first screening month, on the expectation that summer holds more good-weather periods. Phase 3 checks this rather than assuming it.

## D25. The real ships chosen, and why

- Ranking by long runs alone (D24) ignores speed, so all 140 m to 240 m ships were ranked a second time on what the warranty test needs: steaming runs of 24 hours or more whose median speed is between 12.5 and 16 kn, and how many of those hours are in open water (North Sea, Skagerrak, Kattegat) rather than the Great Belt or the Sound. The open-water split uses rough latitude and longitude boxes; Phase 2 replaces it with the wave model's own sea mask.
- Four ships were chosen so that each covers a different case:

| Code | Length | Role |
|---|---|---|
| SHIP-A | 210 m | Main test ship: 95% complete hours, mostly open water, passages at three speed levels (well above, near and well below the warranted speed) |
| SHIP-K | 200 m | Longest runs at warranty speed and the deepest draught (8.9 to 11.9 m) |
| SHIP-C | 140 m | Smallest ship and lightest draught; passage speeds stay between 12.4 and 14.4 kn |
| SHIP-D | 172 m | Control case: steady slow steaming near 10.5 kn on every passage, where a sound analysis should not raise a claim |

- SHIP-L (169 m, the longest single run at warranty speed, 59 hours) is kept in reserve in case SHIP-K loses too many hours to bad weather.
- A ship that changes speed sharply from one passage to the next is most likely following orders. AIS cannot tell ordered slow steaming from a ship that cannot go faster, so such passages are flagged rather than counted as underperformance.
- All five ships were checked by IMO number in public ship registers: each is a container ship, and the registered name and length match the AIS data. The registers disagree in places (one lists two of the ships as a tanker and a service ship), so a type is accepted only when several registers agree.
- Container ships rarely sail truly empty, so the laden and ballast speeds of Clause 29 do not map cleanly onto them. Phase 3 sets the rule (a draught threshold, or treating every passage as laden) and records it here.
- The choice is provisional until Phase 2 shows how many good-weather hours each ship keeps.

## D26. Weather along the real ships' tracks

- Each steaming hour's mean position is snapped to a 0.05° cell, and the weather for every cell a ship visits on a day is fetched once and cached in `real.duckdb` (`app/realdata/weather.py`). Model values are instants, so each AIS hour uses the mean of the values at its start and its end.

| Quantity | Source (Open-Meteo) | Grid | Role |
|---|---|---|---|
| Wind at 10 m | ERA5 reanalysis | 0.25° | Main |
| Wind at 10 m | ECMWF IFS | 9 km | Second opinion |
| Significant wave height | DWD EWAM | 0.05°, Europe | Main |
| Significant wave height | Météo-France MFWAM | 0.08° (3-hourly) | Second opinion |
| Surface current | Météo-France SMOC (with tides) | 0.08° | Speed-through-water estimate |

- Why two sources each: a first test on one day put the Kattegat between 0.96 m and 1.42 m depending on the wave model, on both sides of the 1.25 m limit. An hour's good-weather status comes from the main sources; hours where the second opinion would decide differently are kept and flagged, so the analysis can show how much a result depends on the model.
- EWAM is the main wave source because its 0.05° grid resolves the Kattegat and the Belts; the 0.5° ERA5 wave grid does not. EWAM and MFWAM are archived operational models (from August 2022 and October 2021), not a reanalysis, which is a weaker basis than ERA5 for a disputed claim.
- Beaufort force follows the Met Office Beaufort wind force scale, which is published in whole knots (force 4 is 11 to 16 kn, force 5 starts at 17 kn). Model wind is rounded to the nearest whole knot, half up, before it is classified, as an observer would report it. So 16.4 kn is force 4 and 16.5 kn is force 5.
- Coastal hours: the services always return the nearest sea grid point, however far away, so missing values do not mark the coast. An hour is coastal when the EWAM grid point is more than 10 km from the ship (a processing choice: two grid steps). Coastal hours are never good weather. This replaces the rough boxes of D25.
- The wind service picks a land grid cell by default; requests ask for the sea cell.
- Speed through the water is estimated as speed over ground minus the current's component along the ship's track (the track comes from the previous and next hourly positions). Open-Meteo notes that current accuracy is limited near the coast.
- A missing wave value at a nearby grid point means the ship is in a canal, river or inner fjord; in June 2026 these were SHIP-L's passages up the Elbe and through the Kiel Canal (22 hours) and one hour of SHIP-C in the inner Oslo fjord. Such hours are marked as having no sea-state data, which is not the same as bad weather. No steaming hour was coastal by the 10 km rule: EWAM's grid point was at most 9.5 km from the ship, and at most 5.3 km in the Great Belt.
- AIS timestamps are UTC (D21). Hour-to-hour changes in speed over ground follow the modelled current along the track most closely with no time shift (correlation 0.20 at lag 0, against 0.07 at lag -2, which Danish summer time would have produced), over about 1,200 open-water steaming hours of the five ships.
- First result, June 2026, before the exclusions of Clause 29.3: every chosen ship has at least three runs of 24 hours or more of continuous good-weather steaming, and the second-opinion sources would change that for only one run (SHIP-C).

## D27. Clause 29 assessment of the real ships

The assessment (`app/realdata/clause.py`, `make ais-assess`) reads the warranty from the YAML block of the sample clause, so the numbers live in one place: 13.5 kn laden, 0.5 kn tolerance, so a threshold of 13.0 kn; Beaufort 4 and 1.25 m; 24 continuous hours.

- Every hour gets one status, the first that applies: not steaming, sparse AIS data, canal or river, strait, bad weather, coastal, slow steaming, otherwise assessable.
- Straits (Clause 29.3) are rough boxes for the Great Belt, the Little Belt, the Sound and the Fehmarn Belt, drawn from the chart. The project holds no official limits for straits or traffic separation schemes, so other schemes (for example in the German Bight) are not excluded. This is a known gap.
- Good-weather days. Clause 29.1 asks for 24 hours of continuous steaming in good weather, and Clause 29.3 excludes strait passages from the assessment. A strait or a sparse-data hour therefore does not end a good-weather run, but its speed is left out of that day's average; bad weather, stops, canals and coastal hours do end a run. Runs are cut into non-overlapping 24-hour days from their start, and a day needs at least 12 hours whose speed counts. The strict reading, in which a strait ends the run, is reported next to it: in June 2026 it leaves 4 good-weather days instead of 13, because most runs cross the Great Belt.
- A passage's good-weather speed is the mean of its days' speeds over ground, as noon reports and the clause use. Two sensitivity results sit next to it: the speed through the water (current removed, D26) and the result with the second-opinion weather. A verdict is robust only if all three agree.
- Slow steaming on orders (Clause 29.3) cannot be seen in AIS. A passage whose median speed is more than 2 kn below the warranted speed is treated as likely slow steaming and is reported as not assessed, never as underperformance. This is a processing choice; a real claim would check the charterers' orders.
- All five ships are container ships, so every passage is assessed against the laden warranty (13.5 kn); D25 left this open.
- If a passage's good-weather speed is below the threshold, time lost is the passage distance at the good-weather speed less the same distance at the threshold speed. For every assessed passage the result also states the lowest warranted speed at which a claim would have arisen (good-weather speed plus tolerance), because a fixed sample warranty says little about a fast ship.
- Results, June 2026: 13 good-weather days; 13 passages assessed, all meeting the warranty. The 13.5 kn sample warranty sits below these container ships' normal speeds. The closest case is SHIP-C passage 4 at 13.15 kn, 0.15 kn above the threshold, and it is not robust: with the second-opinion weather it has no good-weather day. All five SHIP-D passages are reported as likely slow steaming (median speeds 7.8 to 10.8 kn), as intended for the control case.
- The Real ships page shows each ship's track on a coastline from Natural Earth (public domain, clipped and thinned to 2°W to 26°E, 50.5°N to 63°N), the hourly speed against the threshold with good-weather days shaded, and the passage table. The API (`/api/real/...`) explains how to build the data when none is present, as on a fresh clone.

## D28. AI features on the real ships, and live sea conditions

Phase 4 puts the language model to work on the real-ship results and adds model weather at any place and time. The rule from the earlier jobs holds: Python computes every number and verdict, the model only writes, and its text is checked before anyone sees it.

- Claim memo (`app/llm/jobs/claim.py`, job L7, `POST /api/real/ships/{code}/claim-memo`). Input is built by `facts.claim_input_from` from the Clause 29 results: a fixed verdict line, the assessed passages, the passages not assessed with their reasons, the objections owners could raise (likely slow steaming, verdicts that change with the second-opinion weather or the current, a strict reading that leaves no day, a verdict resting on one day) and three fixed uncertainty points. The memo must copy the verdict line, have the three sections, name every passage that matters, give one objection per item from the data, describe slow-steaming passages as such, use only passage numbers that exist, put each passage's speed on that passage's line, and pass the number grounding check. A failed memo is rewritten once with the failures listed. The last two checks were added after the model gave a real speed to an invented passage number while the earlier checks passed.
- L7 eval: eight synthetic scenarios run through the same input builder, so it needs no AIS data. Main metric: share of memos that pass every check; target and baseline 100%. On qwen3:4b-instruct all eight pass on the first draft, and so do the memos for all five real ships.
- Ask Sparks prompt v2 adds six tools: the real-ship list, one ship's assessment, one passage explained, a what-if rerun of the assessment with other terms, sea conditions, and the noon-report weather check. The router sends questions that name a ship code, a passage, a named sea area or a reported-weather check straight to the right tool, and reads changed terms (knots, Beaufort, wave height, straits) out of a what-if question. L6 on v2: 100% tool accuracy over the 37 existing questions.
- Sea conditions (`app/realdata/sea.py`, `GET /api/sea`). Wind from the Open-Meteo forecast API for today and the last 80 days, ERA5 before that; waves from DWD EWAM, or Open-Meteo's best global wave model outside Europe or where EWAM has no value; currents from Météo-France SMOC. Places are a named sea area from a short list (the geocoder does not know sea areas), a port or town from the Open-Meteo geocoder, or a position. Results carry the grid point distance, the Clause 29 good-weather verdict per time step, a "not for navigation" note and the attribution.
- Noon-report weather check (`GET /api/reports/{id}/weather-check`, button on the report view). Compares the reported Beaufort force and wave height with the model over the 24 hours before local noon at the reported position, with local noon taken from the longitude. A reported value is consistent when it lies within the model's range widened by 1 Beaufort or 0.5 m; these margins are tool tolerances chosen here, not industry rules. When the report and the model disagree on whether the day is good weather, the result says which way the claim count would move. On the sample ship the check flags days such as 2026-06-05 (reported force 5 and 2.4 m, model force 2 to 3 and about 0.2 m), which is expected: the sample data is synthetic.
- Open-Meteo's free tier is for non-commercial use. A company deployment needs a commercial Open-Meteo plan or another weather provider behind the same functions.

### Later: ships near a place

Showing live ships near a place was considered and left for later. Digitraffic (Fintraffic, Finland) offers free live AIS without a key, but a test in December 2026 returned 991 vessels, all in the northern Baltic (north of about 57.3°N and east of about 17°E), and none in Danish waters or the North Sea, where the real ships sail. It would need a source with wider coverage before it adds to this project.

## D29. Checking the hour classification against independent labels

Phase 5 labels a fixed sample of real-ship hours and scores the classifier against those labels (`app/realdata/labels.py`, `make ais-label`). A label built from the classifier's own inputs would only test the code against itself, so every label comes from evidence the classifier does not read:

| Question | Classifier uses | Label uses |
|---|---|---|
| Under way? | median reported speed over ground | broadcast navigational status, and speed from the raw positions (median of the first and of the last three fixes in the hour) |
| In a strait? | hand-drawn boxes (D27) | channel width across the track on the Natural Earth coastline |
| Good-weather wind? | ERA5 model wind | DMI station observations (10-minute means, averaged per hour), nearest station within 25 km |

- Sample: 30 hours of each status, chosen with a fixed seed, and all 13 canal or river hours: 193 hours. Labels and evidence are written next to the real data (`data/real/labels.csv`) and stay local. Wave height has no independent source here and is not labelled.
- Under way: 138 hours had enough raw reports. Agreement 99.3%; the classifier missed no hour the label calls under way. The one disagreement is SHIP-L slowing near the Elbe mouth: 5.7 kn reported, 4.4 kn from positions.
- Wind: 41 hours had a station within 25 km (median 16.6 km). The good-weather wind verdict agrees in 80.5% of hours (4 hours each way), the Beaufort force is within one force in 92.7% and exact in 29.3%, with no bias (median model minus observed is 0). Most of these hours use the Sjælsmark station, which is inland of the Sound, so the observation is weaker evidence than an offshore one; DMI has few offshore wind stations along these tracks.
- Straits: the geometric test does not confirm the boxes, and it is the test that is too narrow. Land within 10 km on both sides holds in only 2 of 30 strait-box hours, because the Belts are 16 to 30 km wide; the 14 narrow-water hours outside the boxes are all Kiel Canal or Elbe hours, which rightly count as canal or river. The cutoff was not changed after seeing this. Measured instead: where the boxes say strait, the water is a median 27 km wide, but 12 of the 30 hours have open water within 40 km on one side, so the boxes reach into open water at their ends. This supports D27's known gap; official strait and traffic-separation limits would replace the boxes.
- While wiring the command, `make ais-assess` was found to be rejected by the command line (the command was missing from its list); fixed.
