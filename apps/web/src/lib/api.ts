export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function handle<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `Request failed (${r.status}).`;
    try {
      const j = await r.json();
      if (j?.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* keep default */
    }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}

export async function get<T>(path: string): Promise<T> {
  try {
    return await handle<T>(await fetch(`${API}${path}`, { cache: "no-store" }));
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(0, "The Sparks API isn't reachable. Start it with `make dev`, then reload.");
  }
}

export async function post<T>(path: string, body?: unknown): Promise<T> {
  try {
    return await handle<T>(
      await fetch(`${API}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      }),
    );
  } catch (e) {
    if (e instanceof ApiError) throw e;
    throw new ApiError(0, "The Sparks API isn't reachable. Start it with `make dev`, then reload.");
  }
}

export type SseEvent = { type: string; [k: string]: unknown };

/** Parse a text/event-stream body into events. Exported for unit tests. */
export function parseSseChunk(buffer: string): { events: SseEvent[]; rest: string } {
  const events: SseEvent[] = [];
  const blocks = buffer.split(/\r?\n\r?\n/);
  const rest = blocks.pop() ?? "";
  for (const block of blocks) {
    const data = block
      .split(/\r?\n/)
      .filter((l) => l.startsWith("data:"))
      .map((l) => l.slice(5).trimStart())
      .join("\n");
    if (!data) continue;
    try {
      events.push(JSON.parse(data) as SseEvent);
    } catch {
      /* ignore keep-alive or partial lines */
    }
  }
  return { events, rest };
}

/** POST and consume a Server-Sent Events stream. */
export async function stream(
  path: string,
  body: unknown,
  onEvent: (e: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let r: Response;
  try {
    r = await fetch(`${API}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") return;
    onEvent({ type: "error", message: "The Sparks API isn't reachable. Start it with `make dev`, then reload." });
    return;
  }
  if (!r.ok || !r.body) {
    onEvent({ type: "error", message: `Request failed (${r.status}).` });
    return;
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const { events, rest } = parseSseChunk(buf);
    buf = rest;
    events.forEach(onEvent);
  }
}

// ------------------------------------------------------------------ types

export type Status = "ok" | "warning" | "error";

export interface Report {
  report_id: number;
  source: string;
  report_date: string;
  voyage_id: string;
  leg_status: "laden" | "ballast";
  lat: number | null;
  lon: number | null;
  distance_nm: number | null;
  steaming_hours: number | null;
  speed_kn: number | null;
  me_fuel_t: number | null;
  ae_fuel_t: number | null;
  rob_t: number | null;
  bunkers_received_t: number | null;
  beaufort: number | null;
  wave_height_m: number | null;
  draft_mean_m: number | null;
  me_load_pct: number | null;
  rpm: number | null;
  remarks: string;
  status: Status;
  expected_fuel_t: number | null;
  excess_pct: number | null;
  excess_pct_smoothed: number | null;
  co2_t: number | null;
  is_anomaly: boolean | null;
  remark_labels: string | null;
  remark_hours: number | null;
  remark_reason: string | null;
  n_findings: number;
  rules: string | null;
}

export interface Finding {
  finding_id: number;
  report_id: number;
  rule_id: string;
  rule_name: string;
  severity: "error" | "warning";
  message: string;
  values: Record<string, unknown>;
  report_date: string;
  voyage_id: string;
}

export interface Voyage {
  voyage_id: string;
  from_port: string;
  to_port: string;
  start_date: string;
  end_date: string;
  condition: "laden" | "ballast";
  cargo_t: number;
}

export interface EventRow {
  event_id: number;
  date: string;
  type: "hull_cleaning" | "storm" | "detected_change";
  source: "ground_truth" | "detected";
}

export interface Segment {
  start: string;
  end: string;
  slope_pct_per_month: number;
  slope_ci_pct_per_month: [number, number];
  intercept_pct: number;
  n_days: number;
}

export interface FoulingPeriod {
  excess_fuel_t: number;
  excess_cost_usd: number;
  excess_co2_t: number;
  days: number;
}

export interface Performance {
  daily: (Pick<Report, "report_id" | "report_date" | "voyage_id" | "leg_status" | "speed_kn" | "me_fuel_t" | "steaming_hours" | "beaufort" | "status" | "expected_fuel_t" | "excess_pct" | "excess_pct_smoothed" | "is_anomaly" | "remark_labels"> & { fouling_trend_pct: number | null })[];
  model: {
    type: string;
    features: string[];
    coefficients: number[];
    weather_coeff: number;
    laden_adjustment: number;
    train_window: [string, string];
    train_days: number;
    holdout_days: number;
    holdout_mape_pct: number;
    gradient_boosting_mape_pct: number;
    residual_sigma_pct: number;
  };
  trend: { segments: Segment[]; main: Segment | null; current: Segment | null };
  events: EventRow[];
  fouling_cost: {
    since_last_cleaning: FoulingPeriod;
    before_last_cleaning: FoulingPeriod;
    last_cleaning_date: string | null;
    fuel_price_usd_per_t: number;
    price_note: string;
  };
}

export interface Anomaly {
  report_id: number;
  date: string;
  voyage_id: string;
  excess_pct: number;
  beaufort: number;
  speed_kn: number;
  score: number;
  reason: string;
  remark_labels: string | null;
}

export interface Ship {
  name: string;
  type: string;
  deadweight_t: number;
  design_speed_kn: number;
  mcr_kw: number;
  fuel_type: string;
  voyages: number;
  days: number;
  period: [string, string] | null;
}

export interface DataQuality {
  status_counts: Record<Status, number>;
  by_rule: { rule_id: string; rule_name: string; severity: string; count: number }[];
  top_rule: { rule_id: string; rule_name: string; count: number } | null;
}

export interface Health {
  api: string;
  reports: number;
  llm: { running: boolean; model: string; model_available?: boolean; message?: string };
}

export interface Metrics {
  model_mape_pct: number;
  gradient_boosting_mape_pct: number;
  validation?: { recall: number; precision: number; true_positives: number; flagged_rows: number; injected_rows: number };
  fouling_slope?: { estimated_pct_per_month: number; true_pct_per_month: number; error_pct: number };
  cleaning_detection?: { true_date: string; detected_date: string; error_days: number };
}

export interface Grounding {
  ok: boolean;
  checked: number;
  violations: string[];
  reprompted: boolean;
}
