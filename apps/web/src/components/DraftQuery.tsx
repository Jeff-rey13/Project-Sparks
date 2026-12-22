"use client";

import { ButtonGlass } from "@/components/glass/ui/button-glass";
import { ModalGlass } from "@/components/glass/ui/modal-glass";
import { Check, Copy, Mail, RefreshCw } from "lucide-react";
import { useState } from "react";
import { post, type Grounding } from "@/lib/api";
import { Button, Notice } from "./ui";
import { InputGlass } from "@/components/glass/ui/input-glass";

type Draft = { subject: string; body: string; word_count: number; grounding: Grounding; model: string; prompt_version: string };

export function DraftQueryButton({ reportId, label = "Draft query to ship" }: { reportId: number; label?: string }) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = async (fresh = false) => {
    setLoading(true);
    setError(null);
    try {
      const d = await post<Draft>(`/api/reports/${reportId}/draft-query${fresh ? "?fresh=true" : ""}`);
      setDraft(d);
      setSubject(d.subject);
      setBody(d.body);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const copy = async () => {
    await navigator.clipboard.writeText(`Subject: ${subject}\n\n${body}`);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <ModalGlass.Root
      size="lg"
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o && !draft) load();
      }}
    >
      <ModalGlass.Trigger asChild>
        <ButtonGlass variant="secondary" size="sm">
          <Mail size={14} aria-hidden /> {label}
        </ButtonGlass>
      </ModalGlass.Trigger>
      <ModalGlass.Content className="w-[min(640px,94vw)]">
          <ModalGlass.Header>
            <ModalGlass.Title className="display text-lg font-semibold">Query to the master</ModalGlass.Title>
          </ModalGlass.Header>
          <ModalGlass.Description className="mb-3 text-sm text-muted">
            Drafted by the local model from this report’s findings. Edit it, then copy it into your email. Sparks never sends email.
          </ModalGlass.Description>
          {loading && <p className="py-10 text-center text-sm text-muted" role="status">Drafting the query…</p>}
          {error && <Notice tone="error">{error}</Notice>}
          {draft && !loading && (
            <div className="space-y-3">
              <InputGlass id="draft-subject" label="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} className="text-sm" />
              <label className="block text-sm">
                <span className="text-muted">Body</span>
                <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={11} className="glass-field mt-1 w-full px-3 py-2 text-[15px] leading-relaxed" />
              </label>
              <p className="num text-xs text-muted">
                {body.split(/\s+/).filter(Boolean).length} words · grounding: {draft.grounding.checked} numbers checked,{" "}
                {draft.grounding.violations.length} unmatched · {draft.model} · prompt {draft.prompt_version}
              </p>
              {!draft.grounding.ok && (
                <Notice tone="warning">Check these numbers against the report: {draft.grounding.violations.join(", ")}.</Notice>
              )}
              <div className="flex justify-end gap-2">
                <Button variant="ghost" onClick={() => load(true)}>
                  <RefreshCw size={14} aria-hidden /> Redraft
                </Button>
                <Button variant="primary" onClick={copy}>
                  {copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />} {copied ? "Copied" : "Copy email"}
                </Button>
              </div>
            </div>
          )}
      </ModalGlass.Content>
    </ModalGlass.Root>
  );
}
