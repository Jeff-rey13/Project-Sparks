"use client";

import { TabsGlass as Tabs } from "@/components/glass/ui/tabs-glass";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Play, XOctagon } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Button, cx, Notice, PageHeader, Panel, Skeleton } from "@/components/ui";
import { get, post } from "@/lib/api";

type RunRow = {
  official?: boolean;
  limit?: number | null;
  run_id: string;
  timestamp: string;
  job: string;
  model: string;
  prompt_version: string;
  summary: Record<string, number | null | boolean>;
  main_metric: string;
  main_value: number;
  passed: boolean;
};
type RunDetail = RunRow & {
  target: number;
  per_category: Record<string, Record<string, number>>;
  failures: Record<string, unknown>[];
  duration_s: number;
};

const JOBS: [string, string, string][] = [
  ["L1", "Email parser", "Free-format ship emails into structured reports. Compared with a hand-written regex parser."],
  ["L2", "Remarks", "Master’s remarks into cause labels and affected hours."],
  ["L3", "Query drafter", "Clarification emails to the ship: every finding covered, no invented numbers."],
  ["L4", "Investigator", "Multi-step investigation of odd days: is the top-ranked cause the known cause?"],
  ["L5", "Report writer", "Charterer voyage reports and the weekly brief: required facts, no invented numbers."],
  ["L6", "Ask Sparks", "Chat: right tool chosen, right numbers in the answer, citations, refusals."],
];

const fmt = (k: string, v: unknown): string => {
  if (v === null || v === undefined) return "n/a";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") {
    if (/accuracy|f1|coverage|rate|correct|facts|within|exact|length_ok/.test(k) && v <= 1) return `${(v * 100).toFixed(1)}%`;
    return String(v);
  }
  return String(v);
};
const human = (k: string) => k.replace(/_/g, " ").replace(/\bs\b/, "s");

export default function EvalsPage() {
  const qc = useQueryClient();
  const runs = useQuery({ queryKey: ["eval-runs"], queryFn: () => get<RunRow[]>("/api/evals/runs") });
  const status = useQuery({
    queryKey: ["eval-status"],
    queryFn: () => get<{ running: boolean; message: string; done: number; total: number; error: string | null }>("/api/evals/status"),
    refetchInterval: (q) => (q.state.data?.running ? 1500 : false),
  });
  const [tab, setTab] = useState("L1");
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (status.data && !status.data.running) qc.invalidateQueries({ queryKey: ["eval-runs"] });
  }, [status.data?.running, qc, status.data]);

  const start = async (job: string, limit?: number) => {
    setErr(null);
    try {
      await post("/api/evals/run", { job, limit });
      qc.invalidateQueries({ queryKey: ["eval-status"] });
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const latest = useMemo(() => {
    const m: Record<string, RunRow> = {};
    // headline = newest run of the shipped setup; fall back to newest run of any kind
    for (const r of runs.data ?? []) if (r.official && !m[r.job]) m[r.job] = r;
    for (const r of runs.data ?? []) if (!m[r.job]) m[r.job] = r;
    return m;
  }, [runs.data]);

  return (
    <div className="space-y-6">
      <PageHeader title="Evals">
        <div className="flex gap-2">
          <Button onClick={() => start(tab, 10)} disabled={status.data?.running}>
            Quick check ({tab}, 10 cases)
          </Button>
          <Button variant="primary" onClick={() => start(tab)} disabled={status.data?.running}>
            <Play size={14} aria-hidden /> Run {tab} evals
          </Button>
        </div>
      </PageHeader>
      <p className="max-w-[75ch] text-muted">
        Each language-model job has its own test set, built from the generator’s hidden ground truth. Expected values are computed by the code at
        test time, never typed in by hand. A run fails the regression gate if its main score drops more than 5 points.
      </p>
      {err && <Notice tone="error">{err}</Notice>}
      {status.data?.running && (
        <div role="status">
          <div className="mb-1 flex justify-between text-sm">
            <span>{status.data.message}</span>
            <span className="num text-muted">
              {status.data.done} / {status.data.total}
            </span>
          </div>
          <div className="h-1.5 bg-hairline" aria-hidden>
            <div className="h-full bg-ink" style={{ width: `${(status.data.done / Math.max(1, status.data.total)) * 100}%` }} />
          </div>
        </div>
      )}
      {status.data?.error && <Notice tone="error">The eval run stopped: {status.data.error}</Notice>}

      <div className="glass grid grid-cols-2 gap-px overflow-hidden rounded-[var(--radius-panel)] md:grid-cols-3 xl:grid-cols-6">
        {JOBS.map(([j, name]) => {
          const r = latest[j];
          return (
            <button key={j} type="button" onClick={() => setTab(j)} className={cx("press p-4 text-left outline-offset-[-2px] hover:bg-ink/[0.04]", tab === j && "bg-[var(--glass-bg-strong)] shadow-[inset_0_-2px_0_var(--accent)]")}>
              <div className="text-sm text-muted">
                {j} · {name}
              </div>
              <div className={cx("num display text-xl font-semibold", tab === j && "text-accent")}>{r ? fmt(r.main_metric, r.main_value) : "n/a"}</div>
              <div className="text-xs text-muted">{r ? human(r.main_metric) : "No run yet"}</div>
            </button>
          );
        })}
      </div>

      <Tabs.Root value={tab} onValueChange={setTab}>
        <Tabs.List aria-label="LLM jobs" className="mb-4 flex-wrap">
          {JOBS.map(([j, name]) => (
            <Tabs.Trigger key={j} value={j}>
              {j} {name}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
        {JOBS.map(([j, , desc]) => (
          <Tabs.Content key={j} value={j}>
            <JobTab job={j} desc={desc} runs={(runs.data ?? []).filter((r) => r.job === j)} loading={runs.isLoading} />
          </Tabs.Content>
        ))}
      </Tabs.Root>
    </div>
  );
}

function JobTab({ job, desc, runs, loading }: { job: string; desc: string; runs: RunRow[]; loading: boolean }) {
  const [sel, setSel] = useState<string | null>(null);
  const [cmp, setCmp] = useState<string | null>(null);
  const runId = sel ?? runs[0]?.run_id ?? null;
  const detail = useQuery({ queryKey: ["eval-run", runId], queryFn: () => get<RunDetail>(`/api/evals/runs/${runId}`), enabled: !!runId });
  const other = useQuery({ queryKey: ["eval-run", cmp], queryFn: () => get<RunDetail>(`/api/evals/runs/${cmp}`), enabled: !!cmp });

  if (loading) return <Skeleton className="h-64 w-full" />;
  if (!runs.length)
    return (
      <Panel>
        <p className="text-muted">{desc}</p>
        <p className="mt-2">No runs yet for {job}. Use “Run {job} evals” above, or run <code>make eval JOB={job}</code>.</p>
      </Panel>
    );
  const d = detail.data;
  return (
    <div className="space-y-6">
      <p className="text-muted">{desc}</p>
      <Panel title="Run history">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead className="text-left text-muted">
              <tr className="border-b border-hairline">
                <th scope="col" className="py-1.5 pr-3 font-medium">When</th>
                <th scope="col" className="py-1.5 pr-3 font-medium">Model</th>
                <th scope="col" className="py-1.5 pr-3 font-medium">Prompt</th>
                <th scope="col" className="py-1.5 pr-3 text-right font-medium">Score</th>
                <th scope="col" className="py-1.5 pr-3 font-medium">Target</th>
                <th scope="col" className="py-1.5 font-medium">Compare</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.run_id} className={cx("border-b border-hairline/60", r.run_id === runId && "bg-ink/[0.04]")}>
                  <td className="py-1.5 pr-3">
                    <button type="button" onClick={() => setSel(r.run_id)} className="num underline-offset-2 hover:underline">
                      {r.timestamp.replace("T", " ").slice(0, 16)}
                    </button>
                  </td>
                  <td className="pr-3">{r.model}</td>
                  <td className="pr-3">
                    {r.prompt_version}
                    {!r.official && (
                      <span className="ml-2 rounded-full bg-ink/[0.06] px-2 py-0.5 text-xs text-muted">{r.limit ? `quick check, ${r.limit} cases` : "comparison"}</span>
                    )}
                  </td>
                  <td className="num pr-3 text-right">{fmt(r.main_metric, r.main_value)}</td>
                  <td className="pr-3">
                    {r.passed ? (
                      <span className="inline-flex items-center gap-1 text-ok"><CheckCircle2 size={13} aria-hidden /> Met</span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-error"><XOctagon size={13} aria-hidden /> Below</span>
                    )}
                  </td>
                  <td>
                    {r.run_id !== runId && (
                      <Button variant="ghost" className="!px-0" onClick={() => setCmp(cmp === r.run_id ? null : r.run_id)} aria-pressed={cmp === r.run_id}>
                        {cmp === r.run_id ? "Comparing" : "Diff"}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>

      {d && (
        <Panel title={`Run ${d.timestamp.replace("T", " ").slice(0, 16)} · ${d.model} · prompt ${d.prompt_version}`}>
          <div className="grid gap-x-8 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(d.summary).map(([k, v]) => {
              const o = other.data?.summary?.[k];
              return (
                <div key={k} className="flex justify-between gap-3 border-b border-hairline/60 py-1 text-sm">
                  <span className="text-muted">{human(k)}</span>
                  <span className="num">
                    {fmt(k, v)}
                    {other.data && o !== undefined && <span className="ml-2 text-muted">vs {fmt(k, o)}</span>}
                  </span>
                </div>
              );
            })}
          </div>
          {other.data && (
            <p className="mt-2 text-sm text-muted">
              Comparing with {other.data.model} · prompt {other.data.prompt_version} ({other.data.timestamp.slice(0, 16).replace("T", " ")}).
            </p>
          )}
          {Object.keys(d.per_category ?? {}).length > 0 && <CategoryBars job={job} d={d} />}
          <Failures d={d} />
        </Panel>
      )}
    </div>
  );
}

function CategoryBars({ job, d }: { job: string; d: RunDetail }) {
  const rows = Object.entries(d.per_category).map(([k, v]) => {
    if (job === "L1") return { k, a: v.llm, b: v.regex, n: v.n };
    if (job === "L2") return { k, a: v.f1, n: v.support };
    if (job === "L4") return { k, a: v.accuracy, n: v.n };
    return { k, a: v.tool_accuracy, n: v.n };
  });
  return (
    <div className="mt-6">
      <h3 className="mb-2 text-sm font-semibold">
        {job === "L1" ? "Numeric field accuracy by email style" : job === "L2" ? "F1 by label" : job === "L4" ? "Accuracy by cause" : "Tool accuracy by category"}
      </h3>
      {job === "L1" && (
        <div className="mb-2 flex gap-4 text-sm text-muted">
          <span className="inline-flex items-center gap-1.5"><span className="inline-block h-2 w-3 bg-accent" aria-hidden /> Local LLM</span>
          <span className="inline-flex items-center gap-1.5"><span className="inline-block h-2 w-3 bg-contour" aria-hidden /> Regex baseline</span>
        </div>
      )}
      <table className="w-full text-sm">
        <caption className="sr-only">Scores by category</caption>
        <tbody>
          {rows.map((r) => (
            <tr key={r.k}>
              <th scope="row" className="w-36 py-1 pr-3 text-left font-normal text-muted">
                {r.k} <span className="num text-xs">({r.n})</span>
              </th>
              <td className="py-1">
                <div className="flex items-center gap-2">
                  <div className="h-2.5 rounded-r-[4px] bg-accent" style={{ width: `${(r.a ?? 0) * 70}%` }} aria-hidden />
                  <span className="num">{((r.a ?? 0) * 100).toFixed(0)}%</span>
                </div>
                {r.b !== undefined && (
                  <div className="mt-0.5 flex items-center gap-2">
                    <div className="h-2.5 rounded-r-[4px] bg-contour" style={{ width: `${(r.b ?? 0) * 70}%`, minWidth: 2 }} aria-hidden />
                    <span className="num text-muted">{((r.b ?? 0) * 100).toFixed(0)}%</span>
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Failures({ d }: { d: RunDetail }) {
  const [n, setN] = useState(5);
  if (!d.failures?.length) return <p className="mt-6 text-sm text-ok">No failed cases in this run.</p>;
  return (
    <div className="mt-6">
      <h3 className="mb-2 text-sm font-semibold">Failed cases ({d.failures.length}): expected vs actual</h3>
      <ul className="space-y-3">
        {d.failures.slice(0, n).map((f, i) => (
          <li key={i} className="rounded-[10px] border border-hairline bg-ink/[0.03] p-3 text-sm">
            <div className="mb-1 font-medium">{String(f.id)}</div>
            <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-words text-xs leading-snug">{JSON.stringify({ ...f, id: undefined }, null, 1)}</pre>
          </li>
        ))}
      </ul>
      {d.failures.length > n && (
        <Button variant="ghost" className="mt-2" onClick={() => setN((x) => x + 10)}>
          Show more
        </Button>
      )}
    </div>
  );
}
