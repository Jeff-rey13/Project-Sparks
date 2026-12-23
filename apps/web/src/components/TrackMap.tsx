"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

export type TrackPoint = { hour: string; lat: number; lon: number; status: string; sog_kn: number | null };

type Land = { bbox: [number, number, number, number]; rings: [number, number][][] };

export const STATUS_COLOR: Record<string, string> = {
  assessable: "var(--accent)",
  bad_weather: "var(--warning)",
  strait: "var(--contour)",
  slow_steaming: "var(--error)",
  coastal: "var(--ink-muted)",
  canal_or_river: "var(--ink-muted)",
  incomplete_data: "var(--ink-muted)",
  not_steaming: "var(--ink-muted)",
};

const W = 720;
const H = 440;

/** Ship track over a coastline (Natural Earth land, public domain), in a simple equirectangular projection
 * scaled by cos(latitude) so shapes look right at these latitudes. Hours inside good-weather days are drawn
 * larger. */
export function TrackMap({ track, gwHours, label }: { track: TrackPoint[]; gwHours: Set<string>; label: string }) {
  const land = useQuery({
    queryKey: ["land"],
    queryFn: async () => (await fetch("/north-sea-baltic-land.json")).json() as Promise<Land>,
    staleTime: Infinity,
  });

  const view = useMemo(() => {
    const lats = track.map((p) => p.lat);
    const lons = track.map((p) => p.lon);
    if (!lats.length) return null;
    const pad = 0.6;
    let [s, n, w, e] = [Math.min(...lats) - pad, Math.max(...lats) + pad, Math.min(...lons) - pad, Math.max(...lons) + pad];
    const k = Math.cos((((s + n) / 2) * Math.PI) / 180);
    // widen the shorter side so the map keeps the panel's aspect ratio
    const spanX = (e - w) * k;
    const spanY = n - s;
    if (spanX / spanY < W / H) {
      const grow = ((spanY * W) / H / k - (e - w)) / 2;
      w -= grow;
      e += grow;
    } else {
      const grow = ((spanX * H) / W - spanY) / 2;
      s -= grow;
      n += grow;
    }
    const x = (lon: number) => ((lon - w) / (e - w)) * W;
    const y = (lat: number) => H - ((lat - s) / (n - s)) * H;
    return { x, y };
  }, [track]);

  const landPath = useMemo(() => {
    if (!view || !land.data) return "";
    return land.data.rings
      .map((r) => "M" + r.map(([lo, la]) => `${view.x(lo).toFixed(1)},${view.y(la).toFixed(1)}`).join("L") + "Z")
      .join("");
  }, [land.data, view]);

  if (!view) return null;
  const line = track.map((p) => `${view.x(p.lon).toFixed(1)},${view.y(p.lat).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} className="h-auto w-full rounded-[10px] bg-[color-mix(in_oklch,var(--accent)_6%,transparent)]">
      <path d={landPath} fill="var(--contour)" fillOpacity={0.28} stroke="var(--contour)" strokeOpacity={0.7} strokeWidth={0.7} />
      <polyline points={line} fill="none" stroke="var(--ink-muted)" strokeOpacity={0.35} strokeWidth={1} />
      {track.map((p) => {
        const gw = gwHours.has(p.hour);
        return (
          <circle
            key={p.hour}
            cx={view.x(p.lon)}
            cy={view.y(p.lat)}
            r={gw ? 3.2 : 1.8}
            fill={STATUS_COLOR[p.status] ?? "var(--ink-muted)"}
            fillOpacity={gw || p.status === "assessable" ? 0.95 : 0.6}
          >
            <title>{`${p.hour.slice(0, 16).replace("T", " ")} UTC · ${p.status.replace(/_/g, " ")}${p.sog_kn != null ? ` · ${p.sog_kn.toFixed(1)} kn` : ""}`}</title>
          </circle>
        );
      })}
    </svg>
  );
}
