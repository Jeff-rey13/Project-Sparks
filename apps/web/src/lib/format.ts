export const nf = (v: number | null | undefined, digits = 1): string =>
  v === null || v === undefined || Number.isNaN(v)
    ? "n/a"
    : v.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const int = (v: number | null | undefined): string => nf(v, 0);

export const pct = (v: number | null | undefined, digits = 1, signed = true): string =>
  v === null || v === undefined ? "n/a" : `${signed && v > 0 ? "+" : ""}${nf(v, digits)}%`;

export const usd = (v: number | null | undefined): string => {
  if (v === null || v === undefined) return "n/a";
  if (Math.abs(v) >= 10_000) return `USD ${nf(v / 1000, 1)}k`;
  return `USD ${int(v)}`;
};

export function shortDate(iso: string): string {
  const d = new Date(iso + "T00:00:00Z");
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

export function longDate(iso: string): string {
  const d = new Date(iso + "T00:00:00Z");
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

export const LABEL_TEXT: Record<string, string> = {
  weather: "Weather",
  engine: "Engine",
  drifting: "Drifting",
  slow_steaming: "Slow steaming",
  passage: "Strait passage",
  none: "Nothing notable",
};

export const OPERATIONAL = new Set(["engine", "drifting", "slow_steaming"]);
