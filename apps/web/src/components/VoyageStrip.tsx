"use client";

import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { EventRow, Performance, Voyage } from "@/lib/api";
import { LABEL_TEXT, OPERATIONAL, longDate, nf, pct, shortDate } from "@/lib/format";
import { LegendItem } from "./ui";

type Day = Performance["daily"][number];

const DAY_MS = 86_400_000;
const toT = (iso: string) => Date.parse(iso + "T00:00:00Z");

export function VoyageStrip({
  daily,
  voyages,
  events,
  selected,
  onSelect,
  height = 230,
  compact = false,
}: {
  daily: Day[];
  voyages: Voyage[];
  events: EventRow[];
  selected: string | null;
  onSelect: (date: string | null) => void;
  height?: number;
  compact?: boolean;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1000);
  const [hover, setHover] = useState<string | null>(null);
  const [focusIdx, setFocusIdx] = useState<number>(-1);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(320, e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // one entry per date (duplicates collapse to the worst status)
  const days = useMemo(() => {
    const m = new Map<string, Day>();
    const rank = { ok: 0, warning: 1, error: 2 } as const;
    for (const d of daily) {
      const prev = m.get(d.report_date);
      if (!prev || rank[d.status] > rank[prev.status]) m.set(d.report_date, d);
    }
    return [...m.values()].sort((a, b) => a.report_date.localeCompare(b.report_date));
  }, [daily]);

  const t0 = voyages.length ? toT(voyages[0].start_date) : days.length ? toT(days[0].report_date) : 0;
  const t1 = Math.max(voyages.length ? toT(voyages[voyages.length - 1].end_date) : 0, days.length ? toT(days[days.length - 1].report_date) : 0);
  const nDays = Math.max(1, Math.round((t1 - t0) / DAY_MS) + 1);

  const padL = compact ? 8 : 40;
  const padR = 8;
  const innerW = width - padL - padR;
  const x = (iso: string) => padL + ((toT(iso) - t0) / DAY_MS + 0.5) * (innerW / nDays);
  const step = innerW / nDays;

  const lineH = compact ? 70 : 110;
  const tickTop = lineH + 14;
  const tickH = compact ? 22 : 30;
  const bandTop = tickTop + tickH + 10;
  const bandH = 22;
  const axisTop = bandTop + bandH + 4;
  const H = compact ? axisTop + 4 : height;

  const vals = days.flatMap((d) => [d.excess_pct_smoothed, d.fouling_trend_pct]).filter((v): v is number => v !== null);
  const yMax = Math.max(6, Math.ceil((Math.max(...vals, 0) + 1) / 2) * 2);
  const yMin = Math.min(-2, Math.floor(Math.min(...vals, 0) / 2) * 2);
  const y = (v: number) => 8 + (1 - (v - yMin) / (yMax - yMin)) * (lineH - 8);

  const path = (key: "excess_pct_smoothed" | "fouling_trend_pct") => {
    let d = "";
    let prevT: number | null = null;
    let prevSeg = "";
    for (const p of days) {
      const v = p[key];
      if (v === null) {
        prevT = null;
        continue;
      }
      const seg = key === "fouling_trend_pct" ? segmentOf(p.report_date, events) : "";
      const gap = prevT !== null && (toT(p.report_date) - prevT) / DAY_MS > 14;
      const cmd = prevT === null || gap || seg !== prevSeg ? "M" : "L";
      d += `${cmd}${x(p.report_date).toFixed(1)},${y(v).toFixed(1)} `;
      prevT = toT(p.report_date);
      prevSeg = seg;
    }
    return d;
  };

  const months = useMemo(() => {
    const out: { iso: string; label: string }[] = [];
    const d = new Date(t0);
    d.setUTCDate(1);
    d.setUTCMonth(d.getUTCMonth() + 1);
    while (d.getTime() <= t1) {
      out.push({ iso: d.toISOString().slice(0, 10), label: d.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }) });
      d.setUTCMonth(d.getUTCMonth() + 1);
    }
    return out;
  }, [t0, t1]);

  const active = hover ?? selected;
  const activeDay = days.find((d) => d.report_date === active) ?? null;
  const storm = events.filter((e) => e.type === "storm");
  const cleanTrue = events.find((e) => e.type === "hull_cleaning");
  const cleanDet = events.find((e) => e.type === "detected_change");

  const onKey = (e: KeyboardEvent<SVGSVGElement>) => {
    if (!days.length) return;
    let i = focusIdx < 0 ? Math.max(0, days.findIndex((d) => d.report_date === selected)) : focusIdx;
    if (e.key === "ArrowRight") i = Math.min(days.length - 1, i + 1);
    else if (e.key === "ArrowLeft") i = Math.max(0, i - 1);
    else if (e.key === "Home") i = 0;
    else if (e.key === "End") i = days.length - 1;
    else if (e.key === "Enter" || e.key === " ") {
      onSelect(days[i].report_date);
      e.preventDefault();
      return;
    } else if (e.key === "Escape") {
      onSelect(null);
      return;
    } else return;
    e.preventDefault();
    setFocusIdx(i);
    setHover(days[i].report_date);
  };

  const fromPointer = (clientX: number) => {
    const rect = wrapRef.current?.getBoundingClientRect();
    if (!rect || !days.length) return null;
    const px = clientX - rect.left;
    let best: Day | null = null;
    let bd = Infinity;
    for (const d of days) {
      const dd = Math.abs(x(d.report_date) - px);
      if (dd < bd) {
        bd = dd;
        best = d;
      }
    }
    return best && bd < Math.max(6, step) ? best.report_date : null;
  };

  return (
    <div>
      <div ref={wrapRef} className="contours relative" style={{ height: H }}>
        <svg
          width={width}
          height={H}
          role="application"
          aria-roledescription="voyage strip"
          aria-label={`Voyage strip: ${days.length} noon reports. Use left and right arrows to move between days, Enter to open a day.`}
          tabIndex={0}
          onKeyDown={onKey}
          onBlur={() => setHover(null)}
          onMouseMove={(e) => setHover(fromPointer(e.clientX))}
          onMouseLeave={() => setHover(null)}
          onClick={(e) => {
            const d = fromPointer(e.clientX);
            if (d) onSelect(d === selected ? null : d);
          }}
          className="block cursor-crosshair"
        >
          {/* storm shading */}
          {storm.map((s) => (
            <g key={s.event_id}>
              <rect x={x(s.date) - step / 2} y={0} width={step * 4} height={tickTop + tickH} fill="var(--contour)" opacity={0.12} />
              {!compact && (
                <text x={x(s.date) + step * 2} y={11} textAnchor="middle" fontSize={11} fill="var(--ink-muted)">
                  storm
                </text>
              )}
            </g>
          ))}

          {/* zero line + y labels */}
          <line x1={padL} x2={width - padR} y1={y(0)} y2={y(0)} stroke="var(--hairline)" />
          {!compact &&
            [yMin, 0, yMax].map((v) => (
              <text key={v} x={padL - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--ink-muted)" className="num">
                {v > 0 ? `+${v}` : v}%
              </text>
            ))}

          {/* hull cleaning: detected (solid chart line) vs true (contour outline) */}
          {cleanTrue && (
            <g aria-hidden>
              <line x1={x(cleanTrue.date)} x2={x(cleanTrue.date)} y1={4} y2={tickTop + tickH} stroke="var(--contour)" strokeDasharray="2 3" />
            </g>
          )}
          {cleanDet && (
            <g aria-hidden>
              <line x1={x(cleanDet.date)} x2={x(cleanDet.date)} y1={4} y2={tickTop + tickH} stroke="var(--chart-line)" strokeWidth={1} />
              {!compact && (
                <text x={x(cleanDet.date) + 4} y={lineH - 2} fontSize={11} fill="var(--ink)">
                  ⚓ hull cleaning detected {shortDate(cleanDet.date)}
                </text>
              )}
            </g>
          )}

          {/* fouling trend (dashed) + smoothed excess fuel (chart line) */}
          <path d={path("fouling_trend_pct")} fill="none" stroke="var(--chart-line)" strokeWidth={1.5} strokeDasharray="5 4" opacity={0.75} />
          <path d={path("excess_pct_smoothed")} fill="none" stroke="var(--chart-line)" strokeWidth={2} strokeLinejoin="round" />

          {/* day ticks */}
          {days.map((d) => {
            const cx = x(d.report_date);
            const color = d.status === "ok" ? "var(--contour)" : d.status === "warning" ? "var(--warning)" : "var(--error)";
            const isActive = d.report_date === active;
            const op = (d.remark_labels ?? "").split(";").some((l) => OPERATIONAL.has(l));
            return (
              <g key={d.report_date}>
                <rect
                  x={cx - Math.max(1, step * 0.28)}
                  y={tickTop}
                  width={Math.max(2, step * 0.56)}
                  height={tickH}
                  fill={color}
                  opacity={d.status === "ok" ? 0.55 : 1}
                />
                {d.status === "error" && <path d={`M${cx - 4},${tickTop - 9} l8,8 m0,-8 l-8,8`} stroke="var(--error)" strokeWidth={1.8} />}
                {d.status === "warning" && <path d={`M${cx},${tickTop - 10} l4.5,8 h-9 z`} fill="var(--warning)" />}
                {op && <circle cx={cx} cy={tickTop + tickH + 4} r={2} fill="var(--ink)" />}
                {isActive && (
                  <rect x={cx - step / 2 - 1} y={tickTop - 12} width={step + 2} height={tickH + 18} fill="none" stroke="var(--chart-line)" strokeWidth={1.5} />
                )}
              </g>
            );
          })}

          {/* crosshair */}
          {activeDay && <line x1={x(activeDay.report_date)} x2={x(activeDay.report_date)} y1={0} y2={tickTop - 12} stroke="var(--ink-muted)" strokeDasharray="1 2" />}

          {/* voyage bands */}
          {voyages.map((v, i) => {
            const a = x(v.start_date) - step / 2;
            const b = x(v.end_date) + step / 2;
            return (
              <g key={v.voyage_id}>
                <rect x={a} y={bandTop} width={Math.max(1, b - a)} height={bandH} fill={i % 2 ? "var(--paper)" : "var(--paper-raised)"} stroke="var(--hairline)" />
                {b - a > 34 && (
                  <text x={(a + b) / 2} y={bandTop + 15} textAnchor="middle" fontSize={11} fill="var(--ink)">
                    {b - a > 120 ? `${v.voyage_id} · ${v.from_port.split(" ")[0]} to ${v.to_port.split(" ")[0]}` : v.voyage_id}
                  </text>
                )}
              </g>
            );
          })}

          {/* month axis */}
          {!compact &&
            months.map((m) => (
              <text key={m.iso} x={x(m.iso)} y={axisTop + 14} fontSize={11} fill="var(--ink-muted)">
                {m.label}
              </text>
            ))}
        </svg>

        {activeDay && <Tooltip d={activeDay} left={x(activeDay.report_date)} width={width} />}
      </div>
      {!compact && (
        <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
          <LegendItem color="var(--chart-line)" label="Fuel above expected (7-day median)" />
          <LegendItem color="var(--chart-line)" label="Fouling trend" dashed />
          <span className="inline-flex items-center gap-1.5 text-sm text-muted">
            <svg width="10" height="10" aria-hidden><path d="M1,1 l8,8 m0,-8 l-8,8" stroke="var(--error)" strokeWidth="1.8" /></svg> Error
          </span>
          <span className="inline-flex items-center gap-1.5 text-sm text-muted">
            <svg width="10" height="10" aria-hidden><path d="M5,1 l4.5,8 h-9 z" fill="var(--warning)" /></svg> Warning
          </span>
          <span className="inline-flex items-center gap-1.5 text-sm text-muted">
            <svg width="8" height="8" aria-hidden><circle cx="4" cy="4" r="2.5" fill="var(--ink)" /></svg> Operational remark
          </span>
          <LegendItem color="var(--contour)" label="True cleaning date" dashed />
        </div>
      )}
    </div>
  );
}

function segmentOf(date: string, events: EventRow[]) {
  const det = events.find((e) => e.type === "detected_change");
  return det && date > det.date ? "b" : "a";
}

function Tooltip({ d, left, width }: { d: Day; left: number; width: number }) {
  const flip = left > width - 240;
  return (
    <div
      role="tooltip"
      className="num pointer-events-none absolute top-1 z-10 w-56 glass-strong rounded-[10px] px-3 py-2 text-sm"
      style={flip ? { right: width - left + 10 } : { left: left + 10 }}
    >
      <div className="font-semibold">
        {longDate(d.report_date)} · {d.voyage_id}
      </div>
      <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-muted">
        <dt>Fuel vs expected</dt>
        <dd className="text-right text-ink">{pct(d.excess_pct)}</dd>
        <dt>ME fuel</dt>
        <dd className="text-right text-ink">{nf(d.me_fuel_t)} t</dd>
        <dt>Speed</dt>
        <dd className="text-right text-ink">{nf(d.speed_kn)} kn</dd>
        <dt>Wind</dt>
        <dd className="text-right text-ink">BF {d.beaufort ?? "n/a"}</dd>
        <dt>Status</dt>
        <dd className="text-right capitalize text-ink">{d.status}</dd>
      </dl>
      {d.remark_labels && d.remark_labels !== "none" && (
        <div className="mt-1 text-xs text-muted">
          Remark: {d.remark_labels.split(";").map((l) => LABEL_TEXT[l] ?? l).join(", ")}
        </div>
      )}
    </div>
  );
}
