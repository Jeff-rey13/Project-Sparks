"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcw, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Button, Notice, PageHeader, Panel } from "@/components/ui";
import { API, ApiError, get, post } from "@/lib/api";
import { nf } from "@/lib/format";

type UploadResult = { reports: number; rejected_rows: string[]; findings: number };
type ResetResult = { reports: number; findings: number; emails: number };

async function uploadCsv(file: File): Promise<UploadResult> {
  const fd = new FormData();
  fd.append("file", file);
  let r: Response;
  try {
    r = await fetch(`${API}/api/data/upload`, { method: "POST", body: fd });
  } catch {
    throw new ApiError(0, "The NoonGuard API isn't reachable. Start it with `make dev`, then reload.");
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError(r.status, typeof j?.detail === "string" ? j.detail : `Upload failed (${r.status}).`);
  return j as UploadResult;
}

export default function DataPage() {
  const qc = useQueryClient();
  const svd = useQuery({
    queryKey: ["svd"],
    queryFn: () => get<{ standard: string; fields: { field: string; imo: string; element: string; unit: string; iso19848: string }[] }>("/api/standards/svd"),
  });
  const schema = useQuery({ queryKey: ["schema"], queryFn: () => get<{ columns: string[]; required: string[]; max_mb: number }>("/api/data/schema") });
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<"" | "upload" | "reset">("");
  const [error, setError] = useState<string | null>(null);
  const [up, setUp] = useState<UploadResult | null>(null);
  const [reset, setReset] = useState<ResetResult | null>(null);

  const run = async (kind: "upload" | "reset", fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await fn();
      await qc.invalidateQueries();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy("");
    }
  };

  const onFile = (f: File | undefined) => {
    if (!f) return;
    setReset(null);
    run("upload", async () => setUp(await uploadCsv(f)));
  };

  const onReset = () => {
    if (!window.confirm("Replace the current dataset with the generated sample data?")) return;
    setUp(null);
    run("reset", async () => setReset(await post<ResetResult>("/api/data/reset")));
  };

  return (
    <div className="max-w-3xl">
      <PageHeader title="Data" />
      <div className="space-y-6">
        <Panel title="Upload noon reports (CSV)">
          <p className="mb-3 text-sm text-muted">
            Replaces the current dataset. Each row is validated with the same rules as the sample data; rows that can&apos;t be read are listed below and skipped.
          </p>
          {schema.data && (
            <p className="mb-4 text-xs text-muted">
              Columns: <span className="num">{schema.data.columns.join(", ")}</span>. Required: <span className="num">{schema.data.required.join(", ")}</span>. Max {schema.data.max_mb} MB.
            </p>
          )}
          <input ref={input} type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => onFile(e.target.files?.[0])} aria-label="CSV file" />
          <Button variant="primary" onClick={() => input.current?.click()} disabled={!!busy}>
            <Upload size={14} aria-hidden /> {busy === "upload" ? "Validating…" : "Choose CSV"}
          </Button>
          {up && (
            <div className="mt-4 space-y-2">
              <Notice tone={up.rejected_rows.length ? "warning" : "info"}>
                Loaded {nf(up.reports)} reports and raised {nf(up.findings)} findings.
                {up.rejected_rows.length > 0 && ` ${up.rejected_rows.length} rows were skipped.`}
              </Notice>
              {up.rejected_rows.length > 0 && (
                <ul className="max-h-48 list-disc overflow-auto pl-5 text-sm text-muted">
                  {up.rejected_rows.slice(0, 50).map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </Panel>

        <Panel title="Reset to sample data">
          <p className="mb-4 text-sm text-muted">Regenerates the synthetic ship, voyages, reports and emails with the default seed.</p>
          <Button onClick={onReset} disabled={!!busy}>
            <RotateCcw size={14} aria-hidden /> {busy === "reset" ? "Resetting…" : "Reset to sample data"}
          </Button>
          {reset && (
            <div className="mt-4">
              <Notice>
                Sample data restored: {nf(reset.reports)} reports, {nf(reset.findings)} findings, {nf(reset.emails)} emails.
              </Notice>
            </div>
          )}
        </Panel>

        <Panel title="Data standard">
          <p className="mb-3 text-sm text-muted">
            NoonGuard fields map to the Smart Maritime Council Standardised Vessel Dataset ({svd.data?.standard ?? "SVD V2"}). Uploads may use SVD
            column headers (IMO data numbers such as <span className="num">IMO0333</span>) and SVD formats for positions, date-times and fuel codes. Reports can
            be exported as SVD XML from the Reports page.
          </p>
          {svd.data && (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">NoonGuard field to SVD data element mapping</caption>
                <thead>
                  <tr className="border-b border-hairline text-left text-muted">
                    <th className="py-1.5 pr-3 font-medium">NoonGuard field</th>
                    <th className="py-1.5 pr-3 font-medium">IMO data number</th>
                    <th className="py-1.5 pr-3 font-medium">SVD element</th>
                    <th className="py-1.5 pr-3 font-medium">Unit</th>
                    <th className="py-1.5 font-medium">ISO 19848 path</th>
                  </tr>
                </thead>
                <tbody>
                  {svd.data.fields.map((f) => (
                    <tr key={f.field} className="border-b border-hairline/60 align-top">
                      <td className="num py-1.5 pr-3">{f.field}</td>
                      <td className="num py-1.5 pr-3">{f.imo}</td>
                      <td className="py-1.5 pr-3">{f.element}</td>
                      <td className="num py-1.5 pr-3">{f.unit}</td>
                      <td className="num py-1.5 text-muted">{f.iso19848}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        {error && <Notice tone="error">{error}</Notice>}
      </div>
    </div>
  );
}
