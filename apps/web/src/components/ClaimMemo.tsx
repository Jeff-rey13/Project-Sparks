"use client";

import { ButtonGlass } from "@/components/glass/ui/button-glass";
import { ModalGlass } from "@/components/glass/ui/modal-glass";
import { Check, CircleAlert, Copy, FileText, RefreshCw } from "lucide-react";
import { useState } from "react";
import { post } from "@/lib/api";
import { Button, Notice } from "./ui";

type Checks = {
  all_ok: boolean;
  verdict_line: boolean;
  sections: boolean;
  passages: boolean;
  objections_from_data: boolean;
  reasons_correct: boolean;
  grounding: boolean;
  violations?: string[];
};
type Memo = { ship: string; text: string; checks: Checks; word_count: number; reprompted: boolean; model: string; prompt_version: string };

const CHECK_LABELS: [keyof Checks, string][] = [
  ["verdict_line", "Verdict copied from the computed result"],
  ["sections", "Evidence, objections and uncertainty sections present"],
  ["passages", "Every passage that matters is named"],
  ["objections_from_data", "Owners' objections come from the data"],
  ["reasons_correct", "Excluded passages carry their real reason"],
  ["grounding", "Every number matches the assessment"],
];

/** Claim memo drafted by the local model from the Clause 29 results, with the checks it passed. */
export function ClaimMemoButton({ code }: { code: string }) {
  const [open, setOpen] = useState(false);
  const [memo, setMemo] = useState<Memo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = async (fresh = false) => {
    setLoading(true);
    setError(null);
    try {
      setMemo(await post<Memo>(`/api/real/ships/${code}/claim-memo${fresh ? "?fresh=true" : ""}`));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const copy = async () => {
    if (!memo) return;
    await navigator.clipboard.writeText(memo.text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <ModalGlass.Root
      size="lg"
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (o && (!memo || memo.ship !== code)) load();
      }}
    >
      <ModalGlass.Trigger asChild>
        <ButtonGlass variant="secondary" size="sm">
          <FileText size={14} aria-hidden /> Draft claim memo
        </ButtonGlass>
      </ModalGlass.Trigger>
      <ModalGlass.Content className="w-[min(720px,94vw)]">
        <ModalGlass.Header>
          <ModalGlass.Title className="display text-lg font-semibold">Claim memo for {code}</ModalGlass.Title>
        </ModalGlass.Header>
        <ModalGlass.Description className="mb-3 text-sm text-muted">
          Python decides the verdict; the local model only writes it up. The memo is checked against the assessment before you see it.
        </ModalGlass.Description>
        {loading && (
          <p className="py-10 text-center text-sm text-muted" role="status">
            Writing the memo…
          </p>
        )}
        {error && <Notice tone="error">{error}</Notice>}
        {memo && !loading && (
          <div className="space-y-4">
            <pre className="logbook glass-field max-h-[46vh] overflow-auto whitespace-pre-wrap px-4 py-3 text-[14px] leading-relaxed">{memo.text}</pre>
            <ul className="grid gap-1.5 text-sm sm:grid-cols-2">
              {CHECK_LABELS.map(([k, label]) => (
                <li key={k} className="flex items-start gap-2">
                  {memo.checks[k] ? (
                    <Check size={15} className="mt-0.5 shrink-0 text-[var(--ok)]" aria-label="passed" />
                  ) : (
                    <CircleAlert size={15} className="mt-0.5 shrink-0 text-[var(--error)]" aria-label="failed" />
                  )}
                  <span>{label}</span>
                </li>
              ))}
            </ul>
            {!memo.checks.all_ok && <Notice tone="warning">Some checks failed. Read the memo against the passage table before using it.</Notice>}
            <p className="num text-xs text-muted">
              {memo.word_count} words · {memo.reprompted ? "rewritten once after a failed check" : "passed on the first draft"} · {memo.model} · prompt {memo.prompt_version}
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => load(true)}>
                <RefreshCw size={14} aria-hidden /> Redraft
              </Button>
              <Button variant="primary" onClick={copy}>
                {copied ? <Check size={14} aria-hidden /> : <Copy size={14} aria-hidden />} {copied ? "Copied" : "Copy memo"}
              </Button>
            </div>
          </div>
        )}
      </ModalGlass.Content>
    </ModalGlass.Root>
  );
}
