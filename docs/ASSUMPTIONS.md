# Assumptions

Sparks runs on synthetic data. This file lists the assumptions behind the generator and the analysis. Every generator constant lives in [`services/api/app/data/generator_config.yaml`](../services/api/app/data/generator_config.yaml); this page explains them.

## Why synthetic data
Real noon reports are commercially confidential, and real data has no answer key. A generator with a hidden ground truth lets every result be scored: which rows have errors, the true fouling rate, the true hull-cleaning date, and the true cause behind each anomaly.

## The ship
A fictional Supramax bulk carrier, *MV Straits Pioneer* (58,000 dwt, design speed 14 kn, main engine MCR 9,500 kW, burning VLSFO). See [`ship.json`](../services/api/app/data/ship.json). Any resemblance to a real vessel is unintended.

## Operations
- 180 days from 1 June 2026, starting fresh out of drydock.
- A fixed rotation of laden and ballast voyages between Port Hedland, Qingdao, Singapore, Richards Bay and Kaohsiung.
- Port stays of 8–12 days, with no noon report in port.
- Laden ordered speed 12.6–13.6 kn, ballast 13.2–14.2 kn; one voyage (V05) is slow-steamed at 10.5–11.5 kn on charterers' orders.
- 8% of sea days have 23 or 25 steaming hours (time-zone changes).
- Bunkering of 900 t at the next port when ROB falls below 550 t.

## Fuel physics
- Main-engine fuel per day = `k · speed³ · (1 + 0.15 if laden)`, with `k = 0.0095` (about 30 t/day at 14 kn laden).
- Weather penalty = `0.02 · max(0, BF − 3)^1.5` on top of the calm-water fuel.
- Hull fouling grows by 0.045% of fuel per day (about 1.35% a month, about 8% after 180 days). A hull cleaning at the port call nearest day 120 resets it to about 1%.
- Multiplicative noise N(1, 0.02) on every day.
- A four-day storm (Beaufort 7–8) from the first sea day on or after day 68.
- Operational causes per sea day: engine trouble (3.5%, 2–6 h, 10–18% extra fuel), drifting (2.5%, 4–14 h), and manoeuvring near port on the first or last day of a passage.
- Auxiliary engines burn 1.8–2.5 t/day at sea; ME SFOC 175 g/kWh is used to back out an approximate ME power.

These are simplified, textbook-shaped relationships, chosen to be plausible, not calibrated to any specific ship.

## Injected data errors
About 6% of rows get one error of six kinds: misplaced decimal (E-DEC), impossible speed (E-SPD), missing field (E-MISS), negative value (E-NEG), duplicate report (E-DUP), and ROB that doesn't reconcile (E-ROB). The validation rules in `app/pipeline/rules.py` are scored against this list.

## Emissions
- CO₂ = fuel × conversion factor: HFO 3.114, VLSFO/LFO 3.151, MGO/MDO 3.206 t CO₂ per t fuel (IMO factors).
- AER (g CO₂ per dwt-nm) is computed per day and per voyage. It is labelled **indicative only, not an official CII rating** everywhere it appears: an official CII uses annual data, the correct capacity definition, and correction factors that are out of scope.

## Cost
Fuel price is assumed at **USD 600/t** to express the cost of fouling. It is a round illustrative figure, not a market quote.

## Ship emails and remarks
Noon reports also arrive as free-text emails in four styles (telex, key-value, narrative prose and table) and with master's remarks describing the day. They are rendered from the same ground-truth rows, so the LLM parser (L1) and remarks interpreter (L2) can be scored field by field.

## Data standard (SVD V2)
- Field names, units and codes for import and export follow the Smart Maritime Council Standardised Vessel Dataset V2 (May 2025). See DECISIONS.md, D16.
- The sample data has a date per report but no time zone. Exports set the SVD reporting date-time (IMO0603) and the position time stamp to **12:00 UTC**. A real feed should supply the actual UTC time.
- Every exported report is a noon report at sea: event type **EV16**, operation type **OP01** (Sailing), or **OP21** (Drifting) when the remarks are labelled drifting; report type **1** (Noon data report).
- The fictional ship has no IMO number, so IMO0140 is left out of exports rather than invented.
