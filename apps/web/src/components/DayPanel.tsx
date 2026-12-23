"use client";

import { useQuery } from "@tanstack/react-query";
import { MessageSquareText, X } from "lucide-react";
import { useAsk } from "@/app/providers";
import { get, type Finding, type Report } from "@/lib/api";
import { LABEL_TEXT, longDate, nf, pct } from "@/lib/format";
import { DraftQueryButton } from "./DraftQuery";
import { WeatherCheckButton } from "./WeatherCheck";
import { Button, Notice, Panel, Skeleton, StatusChip } from "./ui";

export function DayPanel({ reportId, onClose }: { reportId: number; onClose: () => void }) {
  const { openAsk } = useAsk();
  const q = useQuery({
    queryKey: ["report", reportId],
    queryFn: () => get<Report & { findings: Finding[] }>(`/api/reports/${reportId}`),
  });
  const r = q.data;
  return (
    <Panel
      id="day-panel"
      title={r ? `${longDate(r.report_date)} · ${r.voyage_id}` : "Day"}
      action={
        <button type="button" onClick={onClose} aria-label="Close day panel" className="rounded-[10px] p-1 text-muted hover:text-ink">
          <X size={16} />
        </button>
      }
    >
      {q.isLoading && <Skeleton className="h-40 w-full" />}
      {q.error && <Notice tone="error">{(q.error as Error).message}</Notice>}
      {r && (
        <div className="grid gap-6 md:grid-cols-[1.1fr_1fr]">
          <div>
            <div className="mb-3 flex items-center gap-3">
              <StatusChip status={r.status} />
              <span className="text-sm capitalize text-muted">{r.leg_status}</span>
            </div>
            <dl className="num grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-3">
              <Item k="ME fuel" v={`${nf(r.me_fuel_t)} t`} />
              <Item k="Expected" v={`${nf(r.expected_fuel_t)} t`} />
              <Item k="Fuel vs expected" v={pct(r.excess_pct)} strong />
              <Item k="Speed" v={`${nf(r.speed_kn)} kn`} />
              <Item k="Distance" v={`${nf(r.distance_nm, 0)} nm`} />
              <Item k="Steaming" v={`${nf(r.steaming_hours)} h`} />
              <Item k="Wind" v={`BF ${r.beaufort ?? "n/a"}`} />
              <Item k="Swell" v={`${nf(r.wave_height_m)} m`} />
              <Item k="ME load" v={`${nf(r.me_load_pct)} %`} />
            </dl>
            <div className="mt-4 text-sm">
              <div className="text-muted">Master’s remark</div>
              <p className="logbook mt-0.5">{r.remarks || "n/a"}</p>
              {r.remark_labels && (
                <p className="mt-1 text-muted">
                  Read as: {r.remark_labels.split(";").map((l) => LABEL_TEXT[l] ?? l).join(", ")}
                  {r.remark_hours ? ` · ${nf(r.remark_hours)} h affected` : ""}
                </p>
              )}
            </div>
          </div>
          <div>
            <h3 className="mb-2 text-sm font-semibold">Errors and warnings</h3>
            {r.findings.length === 0 ? (
              <p className="text-sm text-muted">No issues found in this report.</p>
            ) : (
              <ul className="space-y-2">
                {r.findings.map((f) => (
                  <li key={f.finding_id} className="text-sm">
                    <span className="mr-2">
                      <StatusChip status={f.severity} compact />
                    </span>
                    <span className="font-medium">{f.rule_id} {f.rule_name}.</span> {f.message}
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-4 flex flex-wrap gap-2">
              <Button
                variant="primary"
                onClick={() => openAsk(`Why was fuel ${r.excess_pct && r.excess_pct > 0 ? "high" : "unusual"} on ${r.report_date}?`, { date: r.report_date, voyage: r.voyage_id })}
              >
                <MessageSquareText size={14} aria-hidden /> Ask about this day
              </Button>
              {r.findings.some((f) => f.severity === "error" || f.rule_id === "V-006") && <DraftQueryButton reportId={r.report_id} />}
              {r.lat != null && r.lon != null && <WeatherCheckButton reportId={r.report_id} />}
            </div>
          </div>
        </div>
      )}
    </Panel>
  );
}

function Item({ k, v, strong = false }: { k: string; v: string; strong?: boolean }) {
  return (
    <div>
      <dt className="text-muted">{k}</dt>
      <dd className={strong ? "font-semibold text-accent" : undefined}>{v}</dd>
    </div>
  );
}
