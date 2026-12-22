"use client";

import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { axisProps, ChartTooltip, gridProps } from "@/components/charts";
import { ChartFrame, Notice, PageHeader, Panel, Skeleton, Stat } from "@/components/ui";
import { get } from "@/lib/api";
import { int, longDate, nf, shortDate } from "@/lib/format";

type VoyageRow = { voyage_id: string; co2_t: number; fuel_t: number; distance_nm: number; days: number; aer_g_per_dwt_nm: number | null };
type DayRow = { report_id: number; report_date: string; voyage_id: string; co2_t: number; cumulative_co2_t: number; aer_g_per_dwt_nm: number | null; status: string };

export default function EmissionsPage() {
  const v = useQuery({ queryKey: ["em-voyage"], queryFn: () => get<{ rows: VoyageRow[]; aer_label: string }>("/api/analysis/emissions?group_by=voyage") });
  const d = useQuery({ queryKey: ["em-day"], queryFn: () => get<{ rows: DayRow[]; total_co2_t: number; aer_label: string }>("/api/analysis/emissions?group_by=day") });
  const days = (d.data?.rows ?? []).map((r) => ({ ...r, t: Date.parse(r.report_date + "T00:00:00Z") }));
  const aerDays = days.filter((r) => r.aer_g_per_dwt_nm !== null && r.status !== "error" && r.aer_g_per_dwt_nm < 20);
  const tickFmt = (t: number) => shortDate(new Date(t).toISOString().slice(0, 10));
  const label = v.data?.aer_label ?? "Indicative only, not an official CII rating.";
  const totalFuel = (v.data?.rows ?? []).reduce((a, r) => a + r.fuel_t, 0);

  return (
    <div className="space-y-6">
      <PageHeader title="Emissions" />
      {(v.error || d.error) && <Notice tone="error">{((v.error || d.error) as Error).message}</Notice>}
      <Panel>
        {d.data && v.data ? (
          <div className="grid grid-cols-2 gap-6 md:grid-cols-4">
            <Stat label="CO₂ at sea, all voyages" value={`${int(d.data.total_co2_t)} t`} accent />
            <Stat label="Fuel at sea (ME + AE)" value={`${int(totalFuel)} t`} />
            <Stat label="Voyages" value={v.data.rows.length} />
            <Stat label="Conversion factor" value="3.151" sub="t CO₂ per t VLSFO (IMO)" />
          </div>
        ) : (
          <Skeleton className="h-16 w-full" />
        )}
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <ChartFrame
          title="CO₂ per voyage"
          description="Tonnes of CO₂ from main and auxiliary engines at sea."
          table={{ columns: ["Voyage", "CO₂ t", "Fuel t", "Distance nm", "Days"], rows: (v.data?.rows ?? []).map((r) => [r.voyage_id, nf(r.co2_t), nf(r.fuel_t), int(r.distance_nm), r.days]) }}
        >
          <div className="h-64">
            {v.data ? (
              <ResponsiveContainer>
                <BarChart data={v.data.rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barCategoryGap={2}>
                  <CartesianGrid {...gridProps} />
                  <XAxis dataKey="voyage_id" {...axisProps} />
                  <YAxis width={48} {...axisProps} />
                  <Tooltip cursor={{ fill: "var(--hairline)", opacity: 0.3 }} content={<ChartTooltip format={(x) => `${nf(x)} t`} />} />
                  <Bar dataKey="co2_t" name="CO₂" fill="var(--chart-line)" radius={[4, 4, 0, 0]} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <Skeleton className="h-full w-full" />
            )}
          </div>
        </ChartFrame>

        <ChartFrame
          title="Cumulative CO₂"
          description="Running total across all noon reports, tonnes."
          table={{ columns: ["Date", "Voyage", "Day CO₂ t", "Cumulative t"], rows: days.map((r) => [r.report_date, r.voyage_id, nf(r.co2_t, 2), nf(r.cumulative_co2_t)]) }}
        >
          <div className="h-64">
            <ResponsiveContainer>
              <LineChart data={days} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid {...gridProps} />
                <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={tickFmt} {...axisProps} />
                <YAxis width={52} {...axisProps} />
                <Tooltip content={<ChartTooltip format={(x) => `${nf(x)} t`} labelFormat={(l) => longDate(new Date(Number(l)).toISOString().slice(0, 10))} />} />
                <Line dataKey="cumulative_co2_t" name="Cumulative CO₂" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      </div>

      <ChartFrame
        title="Carbon intensity (AER) trend"
        description={
          <>
            Grams of CO₂ per deadweight tonne per nautical mile, per day. <strong className="font-semibold text-ink">{label}</strong>
          </>
        }
        table={{ columns: ["Date", "Voyage", "AER g/dwt·nm"], rows: aerDays.map((r) => [r.report_date, r.voyage_id, nf(r.aer_g_per_dwt_nm, 2)]) }}
      >
        <div className="h-64">
          <ResponsiveContainer>
            <LineChart data={aerDays} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid {...gridProps} />
              <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={tickFmt} {...axisProps} />
              <YAxis width={40} domain={["auto", "auto"]} {...axisProps} />
              <Tooltip content={<ChartTooltip format={(x) => `${nf(x, 2)} g/dwt·nm`} labelFormat={(l) => longDate(new Date(Number(l)).toISOString().slice(0, 10))} />} />
              <Line dataKey="aer_g_per_dwt_nm" name="AER (indicative)" stroke="var(--ink)" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </ChartFrame>
    </div>
  );
}
