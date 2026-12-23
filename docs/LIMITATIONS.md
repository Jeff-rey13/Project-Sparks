# Limitations

Read these before drawing conclusions from any number in Sparks.

## Synthetic data
The sample ship's data is generated (see [ASSUMPTIONS.md](ASSUMPTIONS.md)). The analysis is shown to recover the truth from data that behaves the way the generator assumes. Real noon reports have messier physics (currents, trim, draft changes within a voyage, engine wear, fuel quality), reporting habits, and errors the generator doesn't produce. The metrics here are evidence that the method works, not a performance claim on real fleets.

## One vessel
The noon-report side is built around a single ship. Fleet comparison, sister-ship baselines and vessel-specific sea trials are not modelled.

## Real ships
The real-ship analysis covers five container ships for one month (June 2026) in Danish waters, from AIS alone. Its limits:
- Weather is model data at the nearest grid point (ERA5, DWD EWAM, Météo-France), not an observation at the ship. A second model is used to show when a verdict depends on the choice, and the classification is checked against DMI station wind (see D29), but wave height has no independent check.
- The straits excluded by Clause 29.3 are rough boxes drawn from the chart. The label check in D29 shows they reach into open water at their ends. Official strait and traffic separation scheme limits are not applied.
- Slow steaming on the charterers' orders cannot be seen in AIS. A passage well below the warranted speed is reported as likely slow steaming and left out, never as underperformance.
- The warranty is the sample clause's 13.5 kn, not a real charter party for these ships.
- Open-Meteo's free tier is for non-commercial use. A company deployment needs a commercial plan or another weather provider. Live sea conditions are not for navigation.

## The fuel model is simple
A cube-law baseline plus a Beaufort term. It ignores currents, swell direction, trim, shallow water and draft variation within a condition. Its fouling estimate is accurate on synthetic data (see the README metrics), but on 15 of 20 random seeds within ±25%, not all of them: a short clean-calm sample after drydock limits it.

## Carbon intensity is indicative only
The AER shown is not an official CII rating and must not be used for compliance. An official CII needs a full calendar year, the regulatory capacity definition and correction factors.

## Local model accuracy
The default model is a 4B-parameter local model. It is tested on every job (see the Evals page and `services/api/app/evals/results/`), but:
- eval sets are small (9–100 cases per job) and generated from the same templates as the sample emails, so they measure in-distribution accuracy;
- generated text can be wrong in ways the grounding guard can't catch — the guard checks that every number has a source, not that the sentence around it is right;
- the investigator (L4) gives a ranked likely cause, not a diagnosis.

## Human review is required
Sparks drafts; people decide. It never sends an email to the ship, never changes a report on its own, and marks uncertain extractions for review. "Check before using" notes appear where an answer depends on excluded or uncertain data.

## Single user, single machine
DuckDB allows one writer, so a long batch job blocks the API. There is no authentication, no audit log and no multi-user editing.

## Upload and data standard
CSV upload accepts Sparks' column names or SVD V2 headers (IMO data numbers), up to 5 MB. Only the 16 SVD elements Sparks uses are read; other SVD elements in a file are ignored. Per-consumer fuel breakdowns (boiler, cargo heating, reefers…), per-fuel-type consumption and multiple fuels per report are not modelled. There is no mapping step for other vendors' non-SVD formats, and the SVD XML export is not validated against an XSD because none is published with the SVD documents.
