"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceArea, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { axisProps, ChartTooltip, gridProps } from "@/components/charts";
import { STATUS_COLOR, TrackMap, type TrackPoint } from "@/components/TrackMap";
import { ClaimMemoButton } from "@/components/ClaimMemo";
import { ChartFrame, cx, LegendItem, Notice, PageHeader, Panel, Skeleton, Stat } from "@/components/ui";
import { get } from "@/lib/api";
import { int, nf } from "@/lib/format";

type Terms = { warranted_kn: number; tolerance_kn: number; threshold_kn: number; day_hours: number; slow_steaming_below_kn: number };
type ShipSummary = {
  code: string;
  role: string;
  about: string;
  passages: number;
  gw_days: number;
  assessed_passages: number;
  below_warranty: number;
  not_robust: number;
  min_gw_speed_kn: number | null;
};
type ShipList =
  | { available: false; how: string; attribution: string }
  | { available: true; ships: ShipSummary[]; terms: Terms; reasons: Record<string, string>; attribution: string };
type Passage = {
  passage: number;
  start: string;
  end: string;
  distance_nm: number;
  median_sog_kn: number;
  status: string;
  gw_days: number;
  gw_days_strict: number;
  gw_speed_kn: number | null;
  gw_speed_stw_kn: number | null;
  gw_speed_second_weather_kn: number | null;
  claim_if_warranty_above_kn: number | null;
  time_lost_h: number | null;
  robust: boolean;
};
type GwDay = { passage: number; start: string; end: string; speed_kn: number; stw_kn: number; max_bf: number; max_hs_m: number; speed_hours: number; sources_agree: boolean };
type Detail = { code: string; role: string; about: string; terms: Terms; passages: Passage[]; gw_days: GwDay[]; track: (TrackPoint & { stw_kn: number | null; bf: number | null; hs_m: number | null })[]; attribution: string };

const VERDICT: Record<string, { text: string; cls: string }> = {
  meets_warranty: { text: "Meets warranty", cls: "text-ok" },
  below_warranty: { text: "Below warranty", cls: "text-error" },
  not_assessable_slow_steaming: { text: "Not assessed: slow steaming", cls: "text-muted" },
  not_assessable_no_gw_day: { text: "Not assessed: no good-weather day", cls: "text-muted" },
};

const LEGEND = ["assessable", "bad_weather", "strait", "slow_steaming", "not_steaming"] as const;
const LEGEND_TEXT: Record<string, string> = {
  assessable: "Counts (good weather)",
  bad_weather: "Bad weather",
  strait: "Strait",
  slow_steaming: "Slow steaming",
  not_steaming: "Other / no data",
};

const dt = (iso: string) => new Date(iso.endsWith("Z") ? iso : iso + "Z");
const day = (iso: string) => dt(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const dayHour = (t: number) =>
  new Date(t).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";

export default function RealShipsPage() {
  const list = useQuery({ queryKey: ["real-ships"], queryFn: () => get<ShipList>("/api/real/ships") });
  const [picked, setPicked] = useState<string | null>(null);
  const ships = list.data?.available ? list.data.ships : [];
  const code = picked ?? ships[0]?.code ?? null;
  const detail = useQuery({ queryKey: ["real-ship", code], queryFn: () => get<Detail>(`/api/real/ships/${code}`), enabled: !!code });

  return (
    <div className="space-y-6">
      <PageHeader title="Real ships" />
      <p className="-mt-4 max-w-[75ch] text-muted">
        Five container ships tracked by AIS in Danish waters through June 2026, matched with hourly wind, waves and currents, and assessed
        against the sample charter party&apos;s Clause 29 speed warranty. Ships are shown by code only.
      </p>
      {list.error && <Notice tone="error">{(list.error as Error).message}</Notice>}
      {list.data && !list.data.available && (
        <Notice tone="warning">
          No real-ship data on this machine yet. Real data stays local and is never committed. To build it: <span className="num">{list.data.how}</span>
        </Notice>
      )}

      {list.data?.available ? (
        <div role="tablist" aria-label="Ship" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {ships.map((s) => (
            <button
              key={s.code}
              role="tab"
              aria-selected={s.code === code}
              onClick={() => setPicked(s.code)}
              className={cx(
                "glass rounded-[var(--radius-panel)] px-4 py-3 text-left transition active:scale-[0.99]",
                s.code === code ? "ring-2 ring-accent" : "hover:ring-1 hover:ring-hairline",
              )}
            >
              <div className="flex items-baseline justify-between gap-2">
                <span className="num font-semibold">{s.code}</span>
                <span className="text-xs text-muted">{s.role}</span>
              </div>
              <div className="mt-1 text-sm text-muted">
                {s.gw_days} good-weather {s.gw_days === 1 ? "day" : "days"} · {s.assessed_passages}/{s.passages} passages assessed
              </div>
            </button>
          ))}
        </div>
      ) : (
        list.isLoading && <Skeleton className="h-20 w-full" />
      )}

      {detail.data && list.data?.available && <ShipView d={detail.data} reasons={list.data.reasons} />}
      {detail.isLoading && <Skeleton className="h-96 w-full" />}

      {list.data && <p className="text-xs text-muted">{list.data.attribution} Coastline: made with Natural Earth.</p>}
    </div>
  );
}

function ShipView({ d, reasons }: { d: Detail; reasons: Record<string, string> }) {
  const t = d.terms;
  const assessed = d.passages.filter((p) => p.status === "meets_warranty" || p.status === "below_warranty");
  const gwHours = useMemo(() => {
    const s = new Set<string>();
    for (const g of d.gw_days) for (let h = dt(g.start).getTime(); h < dt(g.end).getTime(); h += 3_600_000) s.add(new Date(h).toISOString().slice(0, 19));
    return s;
  }, [d.gw_days]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const p of d.track) c[p.status] = (c[p.status] ?? 0) + 1;
    return c;
  }, [d.track]);
  // One point per hour, with gaps left empty so the lines break instead of joining across missing data.
  // Hours not under way (in port, drifting) are left out so the chart shows sailing speed only.
  const series = useMemo(() => {
    const by = new Map(d.track.map((p) => [dt(p.hour).getTime(), p]));
    const ts = [...by.keys()];
    if (!ts.length) return [];
    const out: { t: number; sog: number | null; stw: number | null }[] = [];
    for (let t = Math.min(...ts); t <= Math.max(...ts); t += 3_600_000) {
      const p = by.get(t);
      const sailing = p && p.status !== "not_steaming";
      out.push({ t, sog: sailing ? p.sog_kn : null, stw: sailing ? p.stw_kn : null });
    }
    return out;
  }, [d.track]);
  const minGw = assessed.length ? Math.min(...assessed.map((p) => p.gw_speed_kn ?? Infinity)) : null;
  const margin = minGw != null ? minGw - t.threshold_kn : null;
  const fragile = assessed.filter((p) => !p.robust).length;

  return (
    <>
      <Panel>
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <p className="text-muted">{d.about}</p>
          <ClaimMemoButton code={d.code} />
        </div>
        <div className="grid grid-cols-2 gap-6 md:grid-cols-4">
          <Stat label="Good-weather days" value={d.gw_days.length} sub={`${t.day_hours} h each, Clause 29.1`} accent />
          <Stat label="Passages assessed" value={`${assessed.length} of ${d.passages.length}`} sub={assessed.some((p) => p.status === "below_warranty") ? "Some below warranty" : assessed.length ? "All meet the warranty" : "None could be assessed"} />
          <Stat label="Lowest good-weather speed" value={minGw != null ? `${nf(minGw, 2)} kn` : "n/a"} sub={margin != null ? `${margin >= 0 ? "+" : ""}${nf(margin, 2)} kn against ${nf(t.threshold_kn)} kn` : `threshold ${nf(t.threshold_kn)} kn`} />
          <Stat label="Verdicts that depend on the model" value={fragile} sub="Change with second-opinion weather or current" />
        </div>
      </Panel>

      <div className="grid gap-6 xl:grid-cols-[1.15fr_1fr]">
        <Panel title="Track and hour status" dense>
          <div className="mb-3 flex flex-wrap gap-x-4 gap-y-1">
            {LEGEND.map((k) => (
              <LegendItem key={k} color={STATUS_COLOR[k]} label={`${LEGEND_TEXT[k]} (${k === "not_steaming" ? int((counts.not_steaming ?? 0) + (counts.incomplete_data ?? 0) + (counts.coastal ?? 0) + (counts.canal_or_river ?? 0)) : int(counts[k] ?? 0)} h)`} shape="dot" />
            ))}
          </div>
          <TrackMap track={d.track} gwHours={gwHours} label={`Track of ${d.code} with each hour coloured by assessment status`} />
          <p className="mt-2 text-sm text-muted">Larger dots are hours inside a good-weather day. Hover a dot for its time, status and speed.</p>
        </Panel>

        <ChartFrame
          title="Speed against the warranty"
          description={`Hourly speed while under way; gaps are port stays or missing AIS. Shaded bands are good-weather days. The solid line is the warranted ${nf(t.warranted_kn)} kn less the ${nf(t.tolerance_kn)} kn tolerance.`}
          legend={
            <div className="flex flex-wrap gap-4">
              <LegendItem color="var(--chart-line)" label="Speed over ground" />
              <LegendItem color="var(--accent)" label="Through the water (est.)" dashed />
              <LegendItem color="var(--error)" label={`Threshold ${nf(t.threshold_kn)} kn`} />
            </div>
          }
          table={{
            columns: ["Good-weather day (UTC)", "Passage", "Speed kn", "Through water kn", "Max BF", "Max wave m", "Sources agree"],
            rows: d.gw_days.map((g) => [`${dayHour(dt(g.start).getTime())}`, g.passage, nf(g.speed_kn, 2), nf(g.stw_kn, 2), int(g.max_bf), nf(g.max_hs_m, 2), g.sources_agree ? "yes" : "no"]),
          }}
        >
          <div className="h-[22rem]">
            <ResponsiveContainer>
              <LineChart data={series} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid {...gridProps} />
                {d.gw_days.map((g) => (
                  <ReferenceArea key={g.start} x1={dt(g.start).getTime()} x2={dt(g.end).getTime()} fill="var(--accent)" fillOpacity={0.12} strokeOpacity={0} />
                ))}
                <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={(v) => day(new Date(v).toISOString())} {...axisProps} />
                <YAxis width={40} domain={[0, "dataMax + 1"]} {...axisProps} />
                <ReferenceLine y={t.threshold_kn} stroke="var(--error)" strokeWidth={1.5} />
                <Tooltip content={<ChartTooltip format={(x) => `${nf(x)} kn`} labelFormat={(l) => dayHour(Number(l))} />} />
                <Line dataKey="sog" name="Over ground" stroke="var(--chart-line)" strokeWidth={1.4} dot={false} connectNulls={false} isAnimationActive={false} />
                <Line dataKey="stw" name="Through water" stroke="var(--accent)" strokeWidth={1.2} strokeDasharray="4 3" dot={false} connectNulls={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </ChartFrame>
      </div>

      <Panel title="Passages" dense>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Clause 29 assessment of each passage</caption>
            <thead className="text-left text-muted">
              <tr className="border-b border-hairline">
                {["Passage", "Dates (UTC)", "Distance", "Median speed", "Good-weather days", "Good-weather speed", "Through water", "Second-opinion weather", "Verdict", "A claim needs a warranty above"].map((c) => (
                  <th key={c} scope="col" className="py-2 pr-4 font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="num">
              {d.passages.map((p) => {
                const v = VERDICT[p.status] ?? { text: p.status, cls: "" };
                const assessedP = p.status === "meets_warranty" || p.status === "below_warranty";
                return (
                  <tr key={p.passage} className="border-b border-hairline/60 align-top">
                    <td className="py-2 pr-4">{p.passage}</td>
                    <td className="py-2 pr-4 whitespace-nowrap">
                      {day(p.start)} to {day(p.end)}
                    </td>
                    <td className="py-2 pr-4">{int(p.distance_nm)} nm</td>
                    <td className="py-2 pr-4">{nf(p.median_sog_kn)} kn</td>
                    <td className="py-2 pr-4">
                      {p.gw_days}
                      <span className="text-muted" title="Under the strict reading, where straits end a good-weather run">
                        {" "}
                        (strict {p.gw_days_strict})
                      </span>
                    </td>
                    <td className="py-2 pr-4">{p.gw_speed_kn != null ? `${nf(p.gw_speed_kn, 2)} kn` : "n/a"}</td>
                    <td className="py-2 pr-4">{p.gw_speed_stw_kn != null ? `${nf(p.gw_speed_stw_kn, 2)} kn` : "n/a"}</td>
                    <td className="py-2 pr-4">{p.gw_speed_second_weather_kn != null ? `${nf(p.gw_speed_second_weather_kn, 2)} kn` : assessedP ? "no good-weather day" : "n/a"}</td>
                    <td className={cx("py-2 pr-4 font-sans", v.cls)}>
                      {v.text}
                      {assessedP && !p.robust && <div className="text-xs text-warning">Depends on the weather model</div>}
                      {p.time_lost_h != null && <div className="text-xs">{nf(p.time_lost_h)} h lost</div>}
                    </td>
                    <td className="py-2 pr-4">{p.claim_if_warranty_above_kn != null ? `${nf(p.claim_if_warranty_above_kn, 2)} kn` : "n/a"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <details className="mt-4 text-sm text-muted">
          <summary className="cursor-pointer">How an hour is classified</summary>
          <ul className="mt-2 space-y-1">
            {Object.entries(reasons).map(([k, text]) => (
              <li key={k} className="flex items-center gap-2">
                <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: STATUS_COLOR[k] ?? "var(--ink-muted)" }} aria-hidden />
                {text}
              </li>
            ))}
          </ul>
          <p className="mt-2">
            Straits and sparse-data hours do not break a good-weather day, but their speed is left out of the day&apos;s average (decision D27).
            A passage whose median speed is below {nf(t.slow_steaming_below_kn)} kn is treated as likely slow steaming on orders, which AIS cannot
            confirm.
          </p>
        </details>
      </Panel>
    </>
  );
}
