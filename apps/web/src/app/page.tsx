"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import { useAsk } from "@/app/providers";
import { DayPanel } from "@/components/DayPanel";
import { InvestigateCard } from "@/components/Investigate";
import { Notice, Panel, Skeleton, Stat } from "@/components/ui";
import { VoyageStrip } from "@/components/VoyageStrip";
import { get, type Anomaly, type DataQuality, type Performance, type Voyage } from "@/lib/api";
import { LABEL_TEXT, int, longDate, nf, usd } from "@/lib/format";

export default function Overview() {
  const perf = useQuery({ queryKey: ["performance"], queryFn: () => get<Performance>("/api/analysis/performance") });
  const voyages = useQuery({ queryKey: ["voyages"], queryFn: () => get<Voyage[]>("/api/voyages") });
  const dq = useQuery({ queryKey: ["dq"], queryFn: () => get<DataQuality>("/api/data-quality") });
  const anomalies = useQuery({ queryKey: ["anomalies"], queryFn: () => get<Anomaly[]>("/api/analysis/anomalies?limit=3") });
  const [selected, setSelected] = useState<string | null>(null);
  const { setPageContext } = useAsk();

  const day = perf.data?.daily.find((d) => d.report_date === selected) ?? null;
  useEffect(() => {
    setPageContext({ page: "Overview", date: selected ?? undefined, voyage: day?.voyage_id });
  }, [selected, day?.voyage_id, setPageContext]);

  const fc = perf.data?.fouling_cost;
  const before = fc?.before_last_cleaning;
  const since = fc?.since_last_cleaning;

  return (
    <div className="space-y-6">
      <h1 className="sr-only">Overview</h1>
      {perf.error && <Notice tone="error">{(perf.error as Error).message}</Notice>}

      <section aria-labelledby="strip-title" className="glass rounded-[var(--radius-panel)] px-5 pb-4 pt-4">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="strip-title" className="text-base font-semibold">
            Voyage strip
          </h2>
          <p className="text-sm text-muted">One tick per noon report. Hover for details, click or press Enter to open a day.</p>
        </div>
        {perf.data && voyages.data ? (
          <VoyageStrip daily={perf.data.daily} voyages={voyages.data} events={perf.data.events} selected={selected} onSelect={setSelected} />
        ) : (
          <Skeleton className="h-[260px] w-full" />
        )}
      </section>

      {day && <DayPanel reportId={day.report_id} onClose={() => setSelected(null)} />}

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel
          id="fouling"
          title="Cost of fouling"
          action={
            <Link href="/performance" className="text-sm text-muted underline-offset-2 hover:text-ink hover:underline">
              Performance details
            </Link>
          }
        >
          {fc ? (
            <>
              <p className="mb-4 text-sm text-muted">
                Extra fuel caused by hull fouling, from the drydock to the hull cleaning
                {fc.last_cleaning_date ? ` detected on ${longDate(fc.last_cleaning_date)}` : ""}.
              </p>
              <div className="grid grid-cols-3 gap-4">
                <Stat label="Excess fuel" value={`${nf(before?.excess_fuel_t)} t`} accent />
                <Stat label="Excess cost" value={usd(before?.excess_cost_usd)} />
                <Stat label="Excess CO₂" value={`${nf(before?.excess_co2_t)} t`} />
              </div>
              <p className="mt-4 text-sm text-muted">
                Since the cleaning: {nf(since?.excess_fuel_t)} t fuel, {usd(since?.excess_cost_usd)} over {since?.days} report days. Fuel price
                USD {int(fc.fuel_price_usd_per_t)}/t is an assumption.
              </p>
            </>
          ) : (
            <Skeleton className="h-28 w-full" />
          )}
        </Panel>

        <Panel
          id="quality"
          title="Data quality"
          action={
            <Link href="/reports?status=error" className="text-sm text-muted underline-offset-2 hover:text-ink hover:underline">
              See reports with errors
            </Link>
          }
        >
          {dq.data ? (
            <>
              <div className="grid grid-cols-3 gap-4">
                <Stat label="Errors" value={dq.data.status_counts.error} />
                <Stat label="Warnings" value={dq.data.status_counts.warning} />
                <Stat label="Clean reports" value={dq.data.status_counts.ok} />
              </div>
              <ul className="mt-4 space-y-1 text-sm">
                {dq.data.by_rule.slice(0, 4).map((r) => (
                  <li key={r.rule_id + r.severity} className="flex justify-between gap-4">
                    <span>
                      <span className="text-muted">{r.rule_id}</span> {r.rule_name}
                    </span>
                    <span className="num">{r.count}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <Skeleton className="h-28 w-full" />
          )}
        </Panel>
      </div>

      <Panel id="anomalies" title="Latest anomalies">
        {anomalies.data ? (
          <ul className="divide-y divide-hairline">
            {anomalies.data.map((a) => (
              <li key={a.report_id} className="flex flex-wrap items-start justify-between gap-3 py-3 first:pt-0 last:pb-0">
                <div className="min-w-0">
                  <button type="button" onClick={() => setSelected(a.date)} className="num font-semibold underline-offset-2 hover:underline">
                    {longDate(a.date)} · {a.voyage_id}
                  </button>
                  <p className="text-sm">{a.reason}</p>
                  {a.remark_labels && a.remark_labels !== "none" && (
                    <p className="text-sm text-muted">Remarks mention: {a.remark_labels.split(";").map((l) => LABEL_TEXT[l] ?? l).join(", ")}.</p>
                  )}
                </div>
                <InvestigateCard date={a.date} />
              </li>
            ))}
          </ul>
        ) : (
          <Skeleton className="h-32 w-full" />
        )}
      </Panel>
    </div>
  );
}
