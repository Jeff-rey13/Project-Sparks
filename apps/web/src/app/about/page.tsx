"use client";

import { useQuery } from "@tanstack/react-query";
import { get, type Metrics } from "@/lib/api";
import { nf } from "@/lib/format";

type RunRow = { official?: boolean; job: string; main_metric: string; main_value: number; model: string; summary: Record<string, number | null> };

function Architecture() {
  const box = "fill-[var(--paper-raised)] stroke-[var(--hairline)]";
  return (
    <figure className="my-8">
      <svg viewBox="0 0 760 300" role="img" aria-labelledby="arch-title arch-desc" className="w-full">
        <title id="arch-title">Sparks architecture</title>
        <desc id="arch-desc">
          Ship emails go to the L1 parser, then validation and analysis in Python. Language jobs L2 to L6 read the results. Everything runs locally:
          a Next.js web app, a FastAPI service, a DuckDB file and Ollama.
        </desc>
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="var(--ink-muted)" />
          </marker>
        </defs>
        <g fontSize="13" fill="var(--ink)">
          <rect x="10" y="40" width="130" height="56" className={box} />
          <text x="75" y="64" textAnchor="middle">Ship emails</text>
          <text x="75" y="82" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">4 master styles</text>

          <rect x="190" y="40" width="150" height="56" className={box} stroke="var(--accent)" />
          <text x="265" y="64" textAnchor="middle">L1 email parser</text>
          <text x="265" y="82" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">LLM + source-span check</text>

          <rect x="390" y="40" width="170" height="56" className={box} />
          <text x="475" y="64" textAnchor="middle">Validation V-001…007</text>
          <text x="475" y="82" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">Python rules</text>

          <rect x="600" y="40" width="150" height="56" className={box} />
          <text x="675" y="64" textAnchor="middle">Performance · CO₂</text>
          <text x="675" y="82" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">scikit-learn, Theil–Sen</text>

          <rect x="190" y="140" width="150" height="56" className={box} stroke="var(--accent)" />
          <text x="265" y="164" textAnchor="middle">L2 remarks</text>
          <text x="265" y="182" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">causes + hours</text>

          <rect x="390" y="140" width="360" height="56" className={box} stroke="var(--accent)" />
          <text x="570" y="164" textAnchor="middle">L3 queries · L4 investigator · L5 reports · L6 Ask</text>
          <text x="570" y="182" textAnchor="middle" fill="var(--ink-muted)" fontSize="11">tool calling · grounding guard · cached</text>

          <rect x="10" y="240" width="740" height="44" className={box} />
          <text x="380" y="267" textAnchor="middle" fill="var(--ink-muted)" fontSize="12">
            Next.js web app ⇄ FastAPI (REST + SSE) ⇄ DuckDB file · Ollama on the laptop (qwen3 4B instruct, nomic-embed-text) · no data leaves the machine
          </text>
        </g>
        <g stroke="var(--ink-muted)" strokeWidth="1.2" fill="none" markerEnd="url(#arr)">
          <line x1="140" y1="68" x2="186" y2="68" />
          <line x1="340" y1="68" x2="386" y2="68" />
          <line x1="560" y1="68" x2="596" y2="68" />
          <line x1="265" y1="96" x2="265" y2="136" />
          <line x1="340" y1="168" x2="386" y2="168" />
          <line x1="675" y1="96" x2="675" y2="136" />
        </g>
      </svg>
      <figcaption className="mt-2 text-sm text-muted">Python does every calculation. The model reads and writes language, and may only use numbers it can trace to the data.</figcaption>
    </figure>
  );
}

export default function AboutPage() {
  const m = useQuery({ queryKey: ["metrics"], queryFn: () => get<Metrics>("/api/metrics") });
  const runs = useQuery({ queryKey: ["eval-runs"], queryFn: () => get<RunRow[]>("/api/evals/runs") });
  const latest: Record<string, RunRow> = {};
  for (const r of runs.data ?? []) if (r.official && !latest[r.job]) latest[r.job] = r;
  for (const r of runs.data ?? []) if (!latest[r.job]) latest[r.job] = r;
  const p = (v?: number | null) => (v === undefined || v === null ? "n/a" : `${(v * 100).toFixed(0)}%`);

  return (
    <article className="mx-auto max-w-3xl">
      <h1 className="display text-3xl font-semibold">Checking a ship’s noon reports, automatically</h1>
      <div className="logbook mt-6 space-y-5 text-[17px]">
        <p>
          Every day at sea, a ship emails its office a noon report: position, distance, speed, fuel and weather. Masters type them by hand, each in their
          own format. Those numbers decide charter-party claims, emissions reports and when to clean the hull, yet shore teams still check them in
          spreadsheets. Errors slip through, and a slowly fouling hull is spotted late.
        </p>
        <p>
          Sparks reads the emails, checks every report, works out how much fuel the ship <em>should</em> have used, and explains what it finds in plain
          language. It runs entirely on a laptop with a local language model, so no voyage data leaves the machine.
        </p>
      </div>

      <Architecture />

      <h2 className="display mt-10 text-xl font-semibold">Results</h2>
      <p className="mt-2 text-sm text-muted">Live numbers from this installation. Synthetic data with known ground truth, so every score can be checked.</p>
      <table className="num mt-4 w-full text-sm">
        <thead className="text-left text-muted">
          <tr className="border-b border-hairline">
            <th scope="col" className="py-1.5 font-medium">Measure</th>
            <th scope="col" className="py-1.5 text-right font-medium">Result</th>
            <th scope="col" className="py-1.5 text-right font-medium">Target</th>
          </tr>
        </thead>
        <tbody>
          {[
            ["Data errors caught (recall / precision)", m.data?.validation ? `${p(m.data.validation.recall)} / ${p(m.data.validation.precision)}` : "n/a", "95% / 90%"],
            ["Fuel model error on unseen days (MAPE)", m.data ? `${nf(m.data.model_mape_pct)}%` : "n/a", "≤ 5%"],
            ["Fouling trend vs truth", m.data?.fouling_slope ? `${nf(m.data.fouling_slope.error_pct)}% off` : "n/a", "≤ 25%"],
            ["Hull cleaning date", m.data?.cleaning_detection ? `${m.data.cleaning_detection.error_days} days off` : "n/a", "± 3 days"],
            ["L1 email parsing, numeric fields", p(latest.L1?.main_value), "≥ 95%"],
            ["  regex baseline, same emails", p(latest.L1?.summary?.regex_numeric_accuracy), "n/a"],
            ["L2 remarks, macro F1", latest.L2 ? nf(latest.L2.main_value, 2) : "n/a", "≥ 0.85"],
            ["L3 query drafts, findings covered", p(latest.L3?.main_value), "100%"],
            ["L4 investigator, top cause correct", p(latest.L4?.main_value), "≥ 75%"],
            ["L6 Ask, right tool chosen", p(latest.L6?.main_value), "≥ 90%"],
          ].map(([a, b, c]) => (
            <tr key={a} className="border-b border-hairline/60">
              <td className="py-1.5 pr-3">{a}</td>
              <td className="py-1.5 text-right font-semibold">{b}</td>
              <td className="py-1.5 text-right text-muted">{c}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2 className="display mt-10 text-xl font-semibold">How the language model is kept honest</h2>
      <div className="logbook mt-3 space-y-4 text-[17px]">
        <p>
          The model never does arithmetic. It extracts, classifies and writes, and Python supplies every number. A grounding guard checks each number in
          a generated answer against the tool results it was given; if one can’t be traced, the model is asked to rewrite once, and if it still fails
          the answer carries a warning. Extracted email values must be found in the email itself, or the field is marked for a person to check.
        </p>
        <p>
          Every prompt is versioned, every result is cached, and each of the six jobs has its own evaluation set with a regression gate, so a prompt
          change that helps one case but breaks five is caught before it ships.
        </p>
      </div>

      <h2 className="display mt-10 text-xl font-semibold">Limitations</h2>
      <ul className="logbook mt-3 list-disc space-y-2 pl-5 text-[17px]">
        <li>The data is synthetic, generated from physics-based rules for one fictional ship. Real noon reports are messier.</li>
        <li>The carbon intensity shown is indicative only, not an official CII rating.</li>
        <li>A 4-billion-parameter local model makes mistakes. Uncertain fields are flagged and every draft is meant for human review.</li>
        <li>Weather comes from the ship’s own reports. A real performance claim would also need independent weather data.</li>
      </ul>

      <h2 className="display mt-10 text-xl font-semibold">What I would build next</h2>
      <ul className="logbook mt-3 list-disc space-y-2 pl-5 text-[17px]">
        <li>Fleet view: many ships, with sister-ship comparison of fouling rates.</li>
        <li>Hindcast weather data to replace self-reported Beaufort in the baseline.</li>
        <li>A larger model on a company server, compared with the laptop model using the same eval suite.</li>
        <li>Two-way email: queries sent from the app, with the master’s reply parsed back into a corrected report.</li>
      </ul>
    </article>
  );
}
