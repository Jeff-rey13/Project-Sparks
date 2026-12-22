"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
  ZAxis,
} from "recharts";
import { axisProps, ChartTooltip, gridProps } from "@/components/charts";
import { DayPanel } from "@/components/DayPanel";
import { ChartFrame, LegendItem, Notice, PageHeader, Panel, Skeleton, Stat } from "@/components/ui";
import { VoyageStrip } from "@/components/VoyageStrip";
import { get, type Performance, type Voyage } from "@/lib/api";
import { longDate, nf, pct, shortDate } from "@/lib/format";

export default function PerformancePage() {
  const perf = useQuery({ queryKey: ["performance"], queryFn: () => get<Performance>("/api/analysis/performance") });
  const voyages = useQuery({ queryKey: ["voyages"], queryFn: () => get<Voyage[]>("/api/voyages") });
  const [selected, setSelected] = useState<string | null>(null);

  const rows = useMemo(
    () =>
      (perf.data?.daily ?? [])
        .filter((d) => d.status !== "error" && d.expected_fuel_t !== null && d.steaming_hours)
        .map((d) => ({
          ...d,
          actual24: d.me_fuel_t !== null && d.steaming_hours ? +((d.me_fuel_t * 24) / d.steaming_hours).toFixed(1) : null,
          expected24: d.expected_fuel_t !== null && d.steaming_hours ? +((d.expected_fuel_t * 24) / d.steaming_hours).toFixed(1) : null,
          t: Date.parse(d.report_date + "T00:00:00Z"),
        })),
    [perf.data],
  );
  const laden = rows.filter((r) => r.leg_status === "laden");
  const ballast = rows.filter((r) => r.leg_status === "ballast");
  const det = perf.data?.events.find((e) => e.type === "detected_change");
  const m = perf.data?.model;
  const main = perf.data?.trend.main;
  const day = perf.data?.daily.find((d) => d.report_date === selected);
  const tickFmt = (t: number) => shortDate(new Date(t).toISOString().slice(0, 10));

  if (perf.error) return <Notice tone="error">{(perf.error as Error).message}</Notice>;

  return (
    <div className="space-y-6">
      <PageHeader title="Performance" />
      <div className="glass rounded-[var(--radius-panel)] px-5 py-3.5">
        {perf.data && voyages.data ? (
          <VoyageStrip compact daily={perf.data.daily} voyages={voyages.data} events={perf.data.events} selected={selected} onSelect={setSelected} />
        ) : (
          <Skeleton className="h-[120px] w-full" />
        )}
      </div>
      {day && <DayPanel reportId={day.report_id} onClose={() => setSelected(null)} />}

      <Panel id="model-card" title="Baseline fuel model">
        {m && main ? (
          <div className="grid grid-cols-2 gap-6 md:grid-cols-5">
            <Stat label="Holdout error (MAPE)" value={`${nf(m.holdout_mape_pct)}%`} sub={`${m.holdout_days} clean days, days 30-60`} />
            <Stat label="Fouling trend" value={`${pct(main.slope_pct_per_month, 2)}/mo`} sub={`Theil–Sen, ${main.n_days} days`} accent />
            <Stat label="Hull cleaning detected" value={det ? shortDate(det.date) : "n/a"} sub="Piecewise step at a port call" />
            <Stat label="Training window" value={`${m.train_days} days`} sub={`${shortDate(m.train_window[0])} to ${shortDate(m.train_window[1])}`} />
            <Stat label="Gradient boosting" value={`${nf(m.gradient_boosting_mape_pct)}%`} sub="Same holdout, for comparison" />
          </div>
        ) : (
          <Skeleton className="h-20 w-full" />
        )}
        <p className="mt-4 max-w-[75ch] text-sm text-muted">
          Expected fuel follows the cube law: a Ridge regression on speed³ (with a laden term) fitted on clean, calm days from the first 30 days
          after drydock, corrected for weather with a Beaufort term whose size is learned from the data.
        </p>
      </Panel>

      <ChartFrame
        title="Fuel above expected"
        description="After allowing for speed, loading and weather. The dashed line is the fouling trend; it resets at the hull cleaning."
        legend={
          <div className="flex flex-wrap gap-4">
            <LegendItem color="var(--chart-line)" label="7-day median" />
            <LegendItem color="var(--chart-line)" label="Fouling trend" dashed />
            <LegendItem color="var(--contour)" label="Daily value" shape="dot" />
          </div>
        }
        table={{
          columns: ["Date", "Daily %", "7-day median %", "Trend %"],
          rows: rows.map((r) => [r.report_date, nf(r.excess_pct), nf(r.excess_pct_smoothed), nf(r.fouling_trend_pct)]),
        }}
      >
        <div className="h-72">
          <ResponsiveContainer>
            <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid {...gridProps} />
              <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={tickFmt} {...axisProps} />
              <YAxis unit="%" width={44} {...axisProps} />
              <Tooltip content={<ChartTooltip format={(v) => pct(v)} labelFormat={(l) => longDate(new Date(Number(l)).toISOString().slice(0, 10))} />} />
              <ReferenceLine y={0} stroke="var(--ink-muted)" />
              {det && (
                <ReferenceLine
                  x={Date.parse(det.date + "T00:00:00Z")}
                  stroke="var(--ink)"
                  strokeDasharray="2 3"
                  label={{ value: "Hull cleaning", position: "insideTopRight", fill: "var(--ink)", fontSize: 12 }}
                />
              )}
              <Line dataKey="excess_pct" name="Daily" stroke="transparent" dot={{ r: 2.5, fill: "var(--contour)", stroke: "none" }} isAnimationActive={false} />
              <Line dataKey="fouling_trend_pct" name="Fouling trend" stroke="var(--chart-line)" strokeDasharray="5 4" strokeWidth={1.5} dot={false} connectNulls={false} isAnimationActive={false} />
              <Line dataKey="excess_pct_smoothed" name="7-day median" stroke="var(--chart-line)" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </ChartFrame>

      <div className="grid gap-6 lg:grid-cols-2">
        <ChartFrame
          title="Expected vs actual fuel"
          description="Main-engine fuel per 24 hours, t/day."
          legend={
            <div className="flex gap-4">
              <LegendItem color="var(--ink)" label="Actual" />
              <LegendItem color="var(--contour)" label="Expected" dashed />
            </div>
          }
          table={{ columns: ["Date", "Actual t/day", "Expected t/day"], rows: rows.map((r) => [r.report_date, nf(r.actual24), nf(r.expected24)]) }}
        >
          <div className="h-64">
            <ResponsiveContainer>
              <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid {...gridProps} />
                <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={tickFmt} {...axisProps} />
                <YAxis width={40} domain={["auto", "auto"]} {...axisProps} />
                <Tooltip content={<ChartTooltip format={(v) => `${nf(v)} t`} labelFormat={(l) => longDate(new Date(Number(l)).toISOString().slice(0, 10))} />} />
                <Line dataKey="actual24" name="Actual" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} />
                <Line dataKey="expected24" name="Expected" stroke="var(--contour)" strokeWidth={2} strokeDasharray="5 4" dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>

        <ChartFrame
          title="Speed and fuel"
          description="Each dot is a day. Laden days need more fuel at the same speed."
          legend={
            <div className="flex gap-4">
              <LegendItem color="var(--series-1)" label="Laden" shape="dot" />
              <LegendItem color="var(--series-2)" label="Ballast" shape="dot" />
            </div>
          }
          table={{ columns: ["Date", "Condition", "Speed kn", "Fuel t/day"], rows: rows.map((r) => [r.report_date, r.leg_status, nf(r.speed_kn), nf(r.actual24)]) }}
        >
          <div className="h-64">
            <ResponsiveContainer>
              <ScatterChart margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
                <CartesianGrid {...gridProps} />
                <XAxis dataKey="speed_kn" type="number" name="Speed" unit=" kn" domain={["auto", "auto"]} {...axisProps} />
                <YAxis dataKey="actual24" type="number" name="Fuel" width={40} domain={["auto", "auto"]} {...axisProps} />
                <ZAxis range={[64, 64]} />
                <Tooltip content={<ChartTooltip format={(v, k) => (k === "speed_kn" ? `${nf(v)} kn` : `${nf(v)} t/day`)} labelFormat={() => "Day"} />} />
                <Scatter name="Laden" data={laden} fill="var(--series-1)" isAnimationActive={false} />
                <Scatter name="Ballast" data={ballast} fill="var(--series-2)" isAnimationActive={false} />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      </div>
    </div>
  );
}
