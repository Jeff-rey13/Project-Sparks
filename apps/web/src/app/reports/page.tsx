"use client";

import { useQuery } from "@tanstack/react-query";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getExpandedRowModel,
  getSortedRowModel,
  useReactTable,
  type ExpandedState,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDownUp, ChevronRight, Download } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { DraftQueryButton } from "@/components/DraftQuery";
import { WeatherCheckButton } from "@/components/WeatherCheck";
import { cx, Notice, PageHeader, Skeleton, StatusChip } from "@/components/ui";
import { API, get, type Finding, type Report } from "@/lib/api";
import { LABEL_TEXT, nf, pct } from "@/lib/format";

const col = createColumnHelper<Report>();

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label className="flex flex-col text-sm">
      <span className="text-muted">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className="glass-field mt-0.5 min-h-[44px] px-2 py-1.5">
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

export default function ReportsPage() {
  const reports = useQuery({ queryKey: ["reports"], queryFn: () => get<Report[]>("/api/reports") });
  const findings = useQuery({ queryKey: ["findings"], queryFn: () => get<Finding[]>("/api/findings") });
  const [voyage, setVoyage] = useState("");
  const [status, setStatus] = useState("");
  const [rule, setRule] = useState("");
  const [label, setLabel] = useState("");
  const [sorting, setSorting] = useState<SortingState>([]);
  const [expanded, setExpanded] = useState<ExpandedState>({});

  useEffect(() => {
    const s = new URLSearchParams(window.location.search).get("status");
    if (s) setStatus(s);
  }, []);

  const byReport = useMemo(() => {
    const m = new Map<number, Finding[]>();
    for (const f of findings.data ?? []) m.set(f.report_id, [...(m.get(f.report_id) ?? []), f]);
    return m;
  }, [findings.data]);

  const data = useMemo(
    () =>
      (reports.data ?? []).filter(
        (r) =>
          (!voyage || r.voyage_id === voyage) &&
          (!status || r.status === status) &&
          (!rule || (r.rules ?? "").split(",").includes(rule)) &&
          (!label || (r.remark_labels ?? "").split(";").includes(label)),
      ),
    [reports.data, voyage, status, rule, label],
  );

  const columns = useMemo(
    () => [
      col.display({
        id: "expand",
        header: () => <span className="sr-only">Expand</span>,
        cell: ({ row }) => (
          <button
            type="button"
            onClick={row.getToggleExpandedHandler()}
            aria-expanded={row.getIsExpanded()}
            aria-label={`${row.getIsExpanded() ? "Hide" : "Show"} details for ${row.original.report_date}`}
            className="rounded-[10px] p-0.5 text-muted hover:text-ink"
          >
            <ChevronRight size={15} className={cx("transition-transform", row.getIsExpanded() && "rotate-90")} />
          </button>
        ),
      }),
      col.accessor("report_date", { header: "Date", cell: (c) => <span className="whitespace-nowrap">{c.getValue()}</span> }),
      col.accessor("voyage_id", { header: "Voyage" }),
      col.accessor("status", { header: "Status", cell: (c) => <StatusChip status={c.getValue()} /> }),
      col.accessor("speed_kn", { header: "Speed kn", cell: (c) => nf(c.getValue()), meta: { num: true } }),
      col.accessor("distance_nm", { header: "Dist nm", cell: (c) => nf(c.getValue(), 0), meta: { num: true } }),
      col.accessor("me_fuel_t", { header: "ME fuel t", cell: (c) => nf(c.getValue()), meta: { num: true } }),
      col.accessor("excess_pct", { header: "Fuel vs expected", cell: (c) => pct(c.getValue()), meta: { num: true } }),
      col.accessor("rob_t", { header: "ROB t", cell: (c) => nf(c.getValue()), meta: { num: true } }),
      col.accessor("beaufort", { header: "BF", cell: (c) => c.getValue() ?? "n/a", meta: { num: true } }),
      col.accessor("rules", { header: "Rules", cell: (c) => <span className="text-muted">{c.getValue()?.split(",").join(", ") ?? ""}</span> }),
      col.accessor("remark_labels", {
        header: "Remark",
        cell: (c) => {
          const v = c.getValue();
          return v && v !== "none" ? v.split(";").map((l) => LABEL_TEXT[l] ?? l).join(", ") : <span className="text-muted">n/a</span>;
        },
      }),
    ],
    [],
  );

  const table = useReactTable({
    data,
    columns,
    state: { sorting, expanded },
    onSortingChange: setSorting,
    onExpandedChange: setExpanded,
    getRowId: (r) => String(r.report_id),
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getExpandedRowModel: getExpandedRowModel(),
    getRowCanExpand: () => true,
  });

  const csvHref = `${API}/api/export/findings.csv${voyage ? `?voyage=${encodeURIComponent(voyage)}` : ""}`;
  const linkCls = "press glass-strong inline-flex items-center gap-1.5 rounded-[10px] px-3 py-1.5 text-sm font-medium hover:border-contour";

  const voyages = [...new Set((reports.data ?? []).map((r) => r.voyage_id))].sort();
  const rules = [...new Set((findings.data ?? []).map((f) => f.rule_id))].sort();

  return (
    <div>
      <PageHeader title="Reports">
        <div className="flex gap-2">
          <a href={csvHref} download className={linkCls}>
            <Download size={14} aria-hidden /> Findings CSV{voyage ? ` (${voyage})` : ""}
          </a>
          <a href={`${API}/api/export/svd.xml${voyage ? `?voyage=${encodeURIComponent(voyage)}` : ""}`} download className={linkCls} title="Smart Maritime Council Standardised Vessel Dataset, V2">
            <Download size={14} aria-hidden /> SVD XML
          </a>
          {voyage && (
            <a href={`${API}/api/export/voyages/${encodeURIComponent(voyage)}.md`} download className={linkCls}>
              <Download size={14} aria-hidden /> Voyage summary (.md)
            </a>
          )}
        </div>
      </PageHeader>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Select label="Voyage" value={voyage} onChange={setVoyage} options={[["", "All voyages"], ...voyages.map((v) => [v, v] as [string, string])]} />
        <Select label="Status" value={status} onChange={setStatus} options={[["", "Any status"], ["error", "Error"], ["warning", "Warning"], ["ok", "OK"]]} />
        <Select label="Rule" value={rule} onChange={setRule} options={[["", "Any rule"], ...rules.map((r) => [r, r] as [string, string])]} />
        <Select
          label="Remark"
          value={label}
          onChange={setLabel}
          options={[["", "Any remark"], ...Object.entries(LABEL_TEXT).map(([k, v]) => [k, v] as [string, string])]}
        />
        <p className="num ml-auto text-sm text-muted" aria-live="polite">
          {data.length} of {reports.data?.length ?? 0} reports
        </p>
      </div>
      {reports.error && <Notice tone="error">{(reports.error as Error).message}</Notice>}
      {!reports.data ? (
        <Skeleton className="h-96 w-full" />
      ) : data.length === 0 ? (
        <p className="glass rounded-[var(--radius-panel)] p-8 text-center text-muted">No reports match these filters.</p>
      ) : (
        <div className="overflow-x-auto glass-strong rounded-[var(--radius-panel)]">
          <table className="w-full min-w-[980px] text-sm">
            <thead className="text-left text-muted">
              {table.getHeaderGroups().map((hg) => (
                <tr key={hg.id} className="border-b border-hairline">
                  {hg.headers.map((h) => {
                    const num = (h.column.columnDef.meta as { num?: boolean } | undefined)?.num;
                    const sorted = h.column.getIsSorted();
                    return (
                      <th
                        key={h.id}
                        scope="col"
                        aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                        className={cx("px-3 py-2 font-medium", num && "text-right")}
                      >
                        {h.column.getCanSort() && h.id !== "expand" ? (
                          <button type="button" onClick={h.column.getToggleSortingHandler()} className="inline-flex items-center gap-1 hover:text-ink">
                            {flexRender(h.column.columnDef.header, h.getContext())}
                            <ArrowDownUp size={12} aria-hidden className={sorted ? "text-ink" : "opacity-40"} />
                          </button>
                        ) : (
                          flexRender(h.column.columnDef.header, h.getContext())
                        )}
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              {table.getRowModel().rows.map((row) => (
                <Fragment key={row.id}>
                  <tr className={cx("border-b border-hairline/70", row.getIsExpanded() && "bg-ink/[0.04]")}>
                    {row.getVisibleCells().map((c) => {
                      const num = (c.column.columnDef.meta as { num?: boolean } | undefined)?.num;
                      return (
                        <td key={c.id} className={cx("num px-3 py-1.5", num && "text-right")}>
                          {flexRender(c.column.columnDef.cell, c.getContext())}
                        </td>
                      );
                    })}
                  </tr>
                  {row.getIsExpanded() && (
                    <tr className="border-b border-hairline bg-ink/[0.03]">
                      <td />
                      <td colSpan={columns.length - 1} className="px-3 pb-4 pt-1">
                        <Expanded r={row.original} findings={byReport.get(row.original.report_id) ?? []} />
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Expanded({ r, findings }: { r: Report; findings: Finding[] }) {
  return (
    <div className="grid gap-6 md:grid-cols-2">
      <div>
        <h3 className="mb-1 font-semibold">Errors and warnings</h3>
        {findings.length === 0 ? (
          <p className="text-muted">No issues found.</p>
        ) : (
          <ul className="space-y-1.5">
            {findings.map((f) => (
              <li key={f.finding_id}>
                <StatusChip status={f.severity} compact /> <span className="font-medium">{f.rule_id} {f.rule_name}.</span> {f.message}
              </li>
            ))}
          </ul>
        )}
        <div className="mt-3 flex flex-wrap gap-2">
          {findings.some((f) => f.severity === "error" || f.rule_id === "V-006") && <DraftQueryButton reportId={r.report_id} />}
          {r.lat != null && r.lon != null && <WeatherCheckButton reportId={r.report_id} />}
        </div>
      </div>
      <div>
        <h3 className="mb-1 font-semibold">Master’s remark</h3>
        <p className="logbook">{r.remarks || "n/a"}</p>
        {r.remark_labels ? (
          <p className="mt-1 text-muted">
            Interpreted as {r.remark_labels.split(";").map((l) => LABEL_TEXT[l] ?? l).join(", ")}
            {r.remark_hours ? ` for ${nf(r.remark_hours)} h` : ""}. {r.remark_reason}
          </p>
        ) : (
          <p className="mt-1 text-muted">Not interpreted yet. Run “Process all” on the Inbox page.</p>
        )}
        <p className="num mt-2 text-muted">
          Source: {r.source} · AE {nf(r.ae_fuel_t)} t · load {nf(r.me_load_pct)} % · draft {nf(r.draft_mean_m, 2)} m
        </p>
      </div>
    </div>
  );
}
