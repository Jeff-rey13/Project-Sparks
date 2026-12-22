"use client";

import { ChevronDown, Search, Wrench } from "lucide-react";
import { useState } from "react";
import { stream, type Grounding } from "@/lib/api";
import { longDate } from "@/lib/format";
import { Button, cx, Notice } from "./ui";

type Cause = { cause: string; label: string; evidence: string[] };
type Verdict = { causes: Cause[]; top_cause: string; confidence: "low" | "medium" | "high"; confidence_reason: string; action: string; rule?: string | null; model_top_cause?: string };
type Step = { name: string; label: string; args: Record<string, unknown>; result?: unknown };

export function InvestigateCard({ date }: { date: string }) {
  const [state, setState] = useState<"idle" | "running" | "done">("idle");
  const [status, setStatus] = useState<string | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [grounding, setGrounding] = useState<Grounding | null>(null);
  const [stats, setStats] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);

  const run = async () => {
    setState("running");
    setSteps([]);
    setVerdict(null);
    setError(null);
    setStatus("Starting investigation…");
    await stream(`/api/anomalies/${date}/investigate`, undefined, (e) => {
      if (e.type === "status") setStatus(String(e.text));
      if (e.type === "tool_call") setSteps((s) => [...s, { name: String(e.name), label: String(e.label), args: (e.args as Record<string, unknown>) ?? {} }]);
      if (e.type === "tool_result")
        setSteps((s) => {
          const c = [...s];
          for (let i = c.length - 1; i >= 0; i--)
            if (c[i].name === e.name && c[i].result === undefined) {
              c[i] = { ...c[i], result: e.result };
              break;
            }
          return c;
        });
      if (e.type === "final") {
        setVerdict(e.verdict as Verdict);
        setGrounding(e.grounding as Grounding);
        setStats(e.stats as Record<string, unknown>);
      }
      if (e.type === "error") setError(String(e.message));
    });
    setStatus(null);
    setState("done");
  };

  if (state === "idle")
    return (
      <Button onClick={run} aria-label={`Investigate ${longDate(date)}`}>
        <Search size={14} aria-hidden /> Investigate
      </Button>
    );

  return (
    <div className="mt-3 w-full rounded-[10px] border border-hairline bg-ink/[0.03] p-4" aria-live="polite">
      {state === "running" && (
        <div className="text-sm text-muted" role="status">
          <span className="mr-2 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-accent align-middle" aria-hidden />
          {status}
          {steps.length > 0 && <span className="ml-2">({steps.length} step{steps.length === 1 ? "" : "s"})</span>}
        </div>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {verdict && (
        <div>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h4 className="font-semibold">Likely cause: {verdict.causes[0]?.label}</h4>
            <span className="text-sm text-muted">Confidence: {verdict.confidence}</span>
          </div>
          <ol className="mt-2 space-y-2">
            {verdict.causes.map((c, i) => (
              <li key={c.cause} className={cx("text-sm", i > 0 && "text-muted")}>
                <span className="font-medium text-ink">
                  {i + 1}. {c.label}
                </span>
                {c.evidence.length > 0 && (
                  <ul className="ml-5 mt-0.5 list-disc">
                    {c.evidence.map((ev, j) => (
                      <li key={j}>{ev}</li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ol>
          <p className="mt-2 text-sm text-muted">{verdict.confidence_reason}</p>
          {verdict.rule && (
            <p className="mt-1 text-sm text-muted">
              Ranked by the evidence check: {verdict.rule} (the model&apos;s first choice was {verdict.model_top_cause?.replace(/_/g, " ")}.)
            </p>
          )}
          <p className="mt-2 text-sm">
            <span className="font-semibold">Recommended action:</span> {verdict.action}
          </p>
          {grounding && !grounding.ok && (
            <Notice tone="warning">Some numbers couldn’t be matched to the evidence ({grounding.violations.join(", ")}).</Notice>
          )}
          <Button variant="ghost" className="mt-2 !px-0" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
            <Wrench size={13} aria-hidden /> {open ? "Hide working" : "Show working"}
            <ChevronDown size={13} aria-hidden className={cx(open && "rotate-180")} />
          </Button>
          {open && (
            <div className="mt-2 space-y-2 rounded-[10px] border border-hairline bg-ink/[0.03] p-3 text-sm">
              <ol className="space-y-2">
                {steps.map((s, i) => (
                  <li key={i}>
                    <div className="font-medium">
                      {i + 1}. {s.label} <code className="text-xs text-muted">{s.name}({JSON.stringify(s.args)})</code>
                    </div>
                    <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-md bg-ink/[0.04] p-2 text-xs">{JSON.stringify(s.result, null, 1)}</pre>
                  </li>
                ))}
              </ol>
              {stats && (
                <p className="num text-muted">
                  {String(stats.model)} · prompt {String(stats.prompt_version)} · {String(stats.total_s)} s{stats.cached ? " · cached" : ""}
                </p>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
