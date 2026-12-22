"use client";

import type { ReactNode } from "react";

/** Shared Recharts styling: recessive grid and axes (PRD 11.5). */
export const axisProps = {
  stroke: "var(--hairline)",
  tick: { fill: "var(--ink-muted)", fontSize: 12 },
  tickLine: false,
} as const;

export const gridProps = { stroke: "var(--hairline)", strokeDasharray: "0", vertical: false } as const;

export function ChartTooltip({
  active,
  payload,
  label,
  format,
  labelFormat,
}: {
  active?: boolean;
  payload?: { name?: string; value?: number | string; color?: string; dataKey?: string | number }[];
  label?: string | number;
  format?: (v: number, key: string) => string;
  labelFormat?: (l: string | number) => ReactNode;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="num glass-strong rounded-[10px] px-3 py-2 text-sm">
      <div className="mb-1 font-semibold">{labelFormat ? labelFormat(label ?? "") : label}</div>
      {payload
        .filter((p) => p.value !== null && p.value !== undefined)
        .map((p) => (
          <div key={String(p.dataKey)} className="flex items-center justify-between gap-4">
            <span className="inline-flex items-center gap-1.5 text-muted">
              <span className="inline-block h-2 w-2 rounded-full" style={{ background: p.color }} aria-hidden />
              {p.name}
            </span>
            <span>{typeof p.value === "number" && format ? format(p.value, String(p.dataKey)) : p.value}</span>
          </div>
        ))}
    </div>
  );
}
