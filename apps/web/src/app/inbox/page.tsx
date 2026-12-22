"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, CheckCircle2, Circle, Play, Sparkles } from "lucide-react";
import { useMemo, useState } from "react";
import { Button, cx, Notice, PageHeader, Skeleton, StatusChip } from "@/components/ui";
import { get, post, stream, type Status } from "@/lib/api";
import { longDate } from "@/lib/format";
import { InputGlass } from "@/components/glass/ui/input-glass";

type Item = { message_id: number; received_at: string; style_hint: string; parse_status: string; report_id: number | null; preview: string; n_uncertain: number };
type Field = { value: unknown; uncertain: boolean; span: [number, number] | null; corrected: unknown };
type Detail = { message_id: number; received_at: string; raw_text: string; style_hint: string; parse_status: string; report_id: number | null; fields: Record<string, Field> | null; stats?: Record<string, unknown> };

const FIELD_ORDER: [string, string, string?][] = [
  ["report_date", "Date"],
  ["voyage_id", "Voyage"],
  ["lat", "Latitude", "°"],
  ["lon", "Longitude", "°"],
  ["distance_nm", "Distance", "nm"],
  ["steaming_hours", "Steaming hours", "h"],
  ["speed_kn", "Speed", "kn"],
  ["me_fuel_t", "ME fuel", "t"],
  ["ae_fuel_t", "AE fuel", "t"],
  ["rob_t", "ROB", "t"],
  ["bunkers_received_t", "Bunkers received", "t"],
  ["beaufort", "Wind (BF)"],
  ["wave_height_m", "Swell", "m"],
  ["draft_mean_m", "Mean draft", "m"],
  ["me_load_pct", "ME load", "%"],
  ["rpm", "RPM"],
  ["fuel_type", "Fuel type"],
  ["remarks", "Remarks"],
];

const STYLE: Record<string, string> = { telex: "Telex", keyvalue: "Key: value", narrative: "Narrative", table: "Table paste" };

function StatusIcon({ s }: { s: string }) {
  if (s === "accepted") return <CheckCircle2 size={14} className="text-ok" aria-label="Accepted" />;
  if (s === "uncertain") return <AlertTriangle size={14} className="text-warning" aria-label="Parsed, needs review" />;
  if (s === "parsed") return <Check size={14} className="text-ink" aria-label="Parsed" />;
  return <Circle size={12} className="text-contour" aria-label="Not parsed" />;
}

export default function InboxPage() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["inbox"], queryFn: () => get<Item[]>("/api/inbox") });
  const [sel, setSel] = useState<number | null>(null);
  const [job, setJob] = useState<{ done: number; total: number; stage: string; avg?: number | null } | null>(null);
  const [jobError, setJobError] = useState<string | null>(null);

  const counts = useMemo(() => {
    const c = { new: 0, parsed: 0, uncertain: 0, accepted: 0 } as Record<string, number>;
    for (const i of list.data ?? []) c[i.parse_status] = (c[i.parse_status] ?? 0) + 1;
    return c;
  }, [list.data]);

  const processAll = async () => {
    setJobError(null);
    setJob({ done: 0, total: 1, stage: "Starting" });
    await stream("/api/jobs/process", undefined, (e) => {
      if (e.type === "progress") setJob({ done: Number(e.done), total: Number(e.total), stage: String(e.stage), avg: e.avg_s_per_email as number | null });
      if (e.type === "error") setJobError(String(e.message));
      if (e.type === "done") setJob((j) => (j ? { ...j, done: j.total, stage: "Done" } : j));
    });
    qc.invalidateQueries();
  };

  const selected = sel ?? list.data?.[list.data.length - 1]?.message_id ?? null;

  return (
    <div>
      <PageHeader title="Inbox">
        <div className="flex items-center gap-3">
          <p className="num text-sm text-muted">
            {counts.new} new · {counts.parsed + counts.uncertain} parsed · {counts.accepted} accepted
          </p>
          <Button variant="primary" onClick={processAll} disabled={!!job && job.done < job.total}>
            <Play size={14} aria-hidden /> Process all
          </Button>
        </div>
      </PageHeader>
      {job && job.done < job.total && (
        <div className="mb-4" role="status">
          <div className="mb-1 flex justify-between text-sm">
            <span>{job.stage}…</span>
            <span className="num text-muted">
              {job.done} / {job.total}
              {job.avg ? ` · ${job.avg} s per email` : ""}
            </span>
          </div>
          <div className="h-1.5 w-full bg-hairline" aria-hidden>
            <div className="h-full bg-ink transition-all" style={{ width: `${(job.done / Math.max(1, job.total)) * 100}%` }} />
          </div>
        </div>
      )}
      {jobError && <Notice tone="error">{jobError}</Notice>}
      {list.error && <Notice tone="error">{(list.error as Error).message}</Notice>}

      <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
        <nav aria-label="Ship emails" className="max-h-[75vh] overflow-y-auto glass-strong rounded-[var(--radius-panel)]">
          {!list.data ? (
            <Skeleton className="m-3 h-96" />
          ) : list.data.length === 0 ? (
            <p className="p-4 text-sm text-muted">No ship emails yet. Load the sample voyage data from the Overview page.</p>
          ) : (
            <ul>
              {[...list.data].reverse().map((i) => (
                <li key={i.message_id}>
                  <button
                    type="button"
                    onClick={() => setSel(i.message_id)}
                    aria-current={selected === i.message_id ? "true" : undefined}
                    className={cx("block w-full border-b border-hairline px-3 py-2 text-left text-sm hover:bg-ink/[0.04]", selected === i.message_id && "bg-ink/[0.06]")}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="num font-medium">{longDate(i.received_at.slice(0, 10))}</span>
                      <StatusIcon s={i.parse_status} />
                    </div>
                    <div className="truncate text-muted">
                      {STYLE[i.style_hint] ?? i.style_hint} · {i.preview.replace(/\s+/g, " ")}
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>
        {selected !== null && <EmailDetail key={selected} id={selected} />}
      </div>
    </div>
  );
}

function EmailDetail({ id }: { id: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["inbox", id], queryFn: () => get<Detail>(`/api/inbox/${id}`) });
  const [hover, setHover] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<"parse" | "accept" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<{ status: Status; findings: { rule_id: string; message: string }[] } | null>(null);
  const [stats, setStats] = useState<Record<string, unknown> | null>(null);

  const d = q.data;
  const parse = async (fresh = false) => {
    setBusy("parse");
    setError(null);
    try {
      const r = await post<Detail>(`/api/inbox/${id}/parse${fresh ? "?fresh=true" : ""}`);
      qc.setQueryData(["inbox", id], r);
      setStats(r.stats ?? null);
      qc.invalidateQueries({ queryKey: ["inbox"], exact: true });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const accept = async () => {
    if (!d?.fields) return;
    setBusy("accept");
    setError(null);
    const corrections: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(edits)) {
      const orig = d.fields[k]?.value;
      const num = typeof orig === "number" || (orig === null && !["report_date", "voyage_id", "remarks", "fuel_type"].includes(k));
      const parsed = v.trim() === "" ? null : num ? Number(v) : v;
      if (parsed !== orig) corrections[k] = parsed;
    }
    try {
      const r = await post<{ status: Status; findings: { rule_id: string; message: string }[] }>(`/api/inbox/${id}/accept`, { corrections });
      setAccepted(r);
      qc.invalidateQueries();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const span = hover && d?.fields?.[hover]?.span;

  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <section aria-label="Email" className="glass rounded-[var(--radius-panel)] overflow-hidden">
        <header className="flex items-center justify-between border-b border-hairline px-4 py-2 text-sm">
          <span className="font-semibold">Email from the ship</span>
          <span className="text-muted">{d ? STYLE[d.style_hint] : ""}</span>
        </header>
        {!d ? (
          <Skeleton className="m-4 h-64" />
        ) : (
          <pre className="whitespace-pre-wrap break-words p-4 font-mono text-[13px] leading-relaxed">
            {span ? (
              <>
                {d.raw_text.slice(0, span[0])}
                <mark className="rounded-md bg-accent/20 text-ink outline outline-1 outline-accent">{d.raw_text.slice(span[0], span[1])}</mark>
                {d.raw_text.slice(span[1])}
              </>
            ) : (
              d.raw_text
            )}
          </pre>
        )}
      </section>

      <section aria-label="Extracted fields" className="glass @container rounded-[var(--radius-panel)] overflow-hidden">
        <header className="flex items-center justify-between border-b border-hairline px-4 py-2 text-sm">
          <span className="font-semibold">Extracted by the local model</span>
          {d?.fields && (
            <Button variant="ghost" onClick={() => parse(true)} disabled={!!busy}>
              Re-parse
            </Button>
          )}
        </header>
        <div className="p-4">
          {error && <Notice tone="error">{error}</Notice>}
          {d && !d.fields && (
            <div className="py-8 text-center">
              <p className="mb-3 text-sm text-muted">Not parsed yet.</p>
              <Button variant="primary" onClick={() => parse()} disabled={!!busy}>
                <Sparkles size={14} aria-hidden /> {busy === "parse" ? "Reading the email…" : "Parse email"}
              </Button>
            </div>
          )}
          {d?.fields && (
            <>
              <p className="mb-3 text-sm text-muted">
                Hover a field to see where it came from. Fields marked <AlertTriangle size={12} className="inline text-warning" aria-hidden /> need a check: the
                value is missing or wasn’t found in the email.
              </p>
              {/* two columns only when the panel itself is wide enough, not the viewport */}
              <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 text-sm @xl:grid-cols-2">
                {FIELD_ORDER.map(([k, label, unit]) => {
                  const f = d.fields![k];
                  if (!f) return null;
                  const val = edits[k] ?? (f.value === null || f.value === undefined ? "" : String(f.value));
                  return (
                    <div
                      key={k}
                      onMouseEnter={() => setHover(k)}
                      onMouseLeave={() => setHover(null)}
                      onFocus={() => setHover(k)}
                      onBlur={() => setHover(null)}
                      className={cx("flex items-center gap-2 rounded-[10px] px-1 py-0.5", k === "remarks" && "@xl:col-span-2", hover === k && "bg-accent/10")}
                    >
                      <dt className="w-28 shrink-0 text-muted">
                        <label htmlFor={`f-${k}`}>{label}</label>
                      </dt>
                      <dd className="flex min-w-0 flex-1 items-center gap-1">
                        <InputGlass
                          id={`f-${k}`}
                          value={val}
                          size="sm"
                          disabled={d.parse_status === "accepted"}
                          onChange={(e) => setEdits((x) => ({ ...x, [k]: e.target.value }))}
                          aria-describedby={f.uncertain ? `u-${k}` : undefined}
                          className="num min-w-0 flex-1"
                        />
                        <span className="w-6 shrink-0 text-muted">{unit}</span>
                        {f.uncertain && (
                          <span id={`u-${k}`} className="inline-flex items-center text-warning" title="Check this value">
                            <AlertTriangle size={13} aria-hidden />
                            <span className="sr-only">Check this value</span>
                          </span>
                        )}
                      </dd>
                    </div>
                  );
                })}
              </dl>
              {stats && (
                <p className="num mt-3 text-xs text-muted">
                  {stats.cached ? "From cache" : `${String(stats.wall_s)} s · ${String(stats.tokens_per_s)} tokens/s`}
                </p>
              )}
              <div className="mt-4 flex items-center justify-between gap-3">
                {accepted ? (
                  <p className="text-sm" role="status">
                    Accepted into reports. Validation: <StatusChip status={accepted.status} />
                    {accepted.findings.length > 0 && <span className="text-muted"> ({accepted.findings.map((f) => f.rule_id).join(", ")})</span>}
                  </p>
                ) : d.parse_status === "accepted" ? (
                  <p className="text-sm text-muted">Already accepted into reports.</p>
                ) : (
                  <span className="text-sm text-muted">{Object.keys(edits).length ? "Your corrections will be saved as new test cases." : ""}</span>
                )}
                <Button variant="primary" onClick={accept} disabled={!!busy || d.parse_status === "accepted" || !!accepted}>
                  <Check size={14} aria-hidden /> {busy === "accept" ? "Checking…" : "Accept into reports"}
                </Button>
              </div>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
