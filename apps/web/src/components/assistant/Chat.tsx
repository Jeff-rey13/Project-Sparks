"use client";

import { AlertTriangle, ChevronDown, FileText, Send, Square, Wrench } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button, cx, Notice } from "@/components/ui";
import { stream, type Grounding, type SseEvent } from "@/lib/api";
import { longDate } from "@/lib/format";

export const SUGGESTED = [
  "Is the ship using more fuel than it should?",
  "What went wrong in the data this month?",
  "Summarise voyage V03 for the charterer.",
  "How much has hull fouling cost since the last cleaning?",
  "Why was fuel high on the day with the most excess?",
  "Did voyage V03 meet the charter-party speed and consumption warranty?",
  "Which days had engine problems according to the remarks?",
];

type ToolStep = { name: string; label: string; args: Record<string, unknown>; result?: unknown };
type Turn = {
  id: number;
  question: string;
  answer: string;
  status: string | null;
  steps: ToolStep[];
  citations: { doc: string; section: string }[];
  checkNote: string | null;
  grounding: Grounding | null;
  stats: Record<string, unknown> | null;
  error: string | null;
  done: boolean;
  refused?: boolean;
  context?: { voyage?: string; date?: string };
};

function voyageOf(text: string): string | undefined {
  return text.match(/\bV0?\d\b/i)?.[0].toUpperCase().replace(/^V(\d)$/, "V0$1");
}

function dateOf(text: string): string | undefined {
  return text.match(/\d{4}-\d{2}-\d{2}/)?.[0];
}

export function Chat({
  prefill,
  context,
  compact = false,
  onBusyChange,
}: {
  prefill?: string | null;
  context?: { voyage?: string; date?: string; page?: string };
  compact?: boolean;
  /** Lets the surrounding panel animate Albie while an answer is being worked out. */
  onBusyChange?: (busy: boolean) => void;
}) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState(prefill ?? "");
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    onBusyChange?.(busy);
  }, [busy, onBusyChange]);

  // a new prefill (e.g. "Ask about this day") replaces the draft; adjust state during render
  const [lastPrefill, setLastPrefill] = useState(prefill);
  if (prefill !== lastPrefill) {
    setLastPrefill(prefill);
    if (prefill) setInput(prefill);
  }
  useEffect(() => {
    if (prefill) inputRef.current?.focus();
  }, [prefill]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  const update = (id: number, f: (t: Turn) => Turn) => setTurns((ts) => ts.map((t) => (t.id === id ? f(t) : t)));

  const send = useCallback(
    async (q: string) => {
      const question = q.trim();
      if (!question || busy) return;
      const id = Date.now();
      const ctx = { voyage: voyageOf(question) ?? context?.voyage, date: dateOf(question) ?? context?.date };
      setTurns((ts) => [
        ...ts,
        { id, question, answer: "", status: "Reading the question…", steps: [], citations: [], checkNote: null, grounding: null, stats: null, error: null, done: false, context: ctx },
      ]);
      setInput("");
      setBusy(true);
      const ac = new AbortController();
      abortRef.current = ac;
      const history = turns.flatMap((t) => [
        { role: "user", content: t.question },
        { role: "assistant", content: t.answer },
      ]);
      await stream(
        "/api/assistant/chat",
        { message: question, history, context: context ?? {} },
        (e: SseEvent) => {
          update(id, (t) => {
            switch (e.type) {
              case "status":
                return { ...t, status: String(e.text) };
              case "tool_call":
                return { ...t, steps: [...t.steps, { name: String(e.name), label: String(e.label), args: (e.args as Record<string, unknown>) ?? {} }] };
              case "tool_result": {
                const steps = [...t.steps];
                for (let i = steps.length - 1; i >= 0; i--)
                  if (steps[i].name === e.name && steps[i].result === undefined) {
                    steps[i] = { ...steps[i], result: e.result };
                    break;
                  }
                return { ...t, steps };
              }
              case "citation":
                return t.citations.some((c) => c.doc === e.doc && c.section === e.section)
                  ? t
                  : { ...t, citations: [...t.citations, { doc: String(e.doc), section: String(e.section) }] };
              case "token":
                return { ...t, answer: t.answer + String(e.text), status: null };
              case "replace":
                return { ...t, answer: String(e.text) };
              case "final":
                return {
                  ...t,
                  answer: String(e.text ?? t.answer),
                  checkNote: (e.check_note as string) ?? null,
                  grounding: (e.grounding as Grounding) ?? null,
                  stats: (e.stats as Record<string, unknown>) ?? null,
                  refused: Boolean(e.refused),
                  status: null,
                  done: true,
                };
              case "error":
                return { ...t, error: String(e.message), status: null, done: true };
              default:
                return t;
            }
          });
        },
        ac.signal,
      );
      update(id, (t) => ({ ...t, done: true, status: null }));
      setBusy(false);
    },
    [busy, context, turns],
  );

  const stop = () => {
    abortRef.current?.abort();
    setBusy(false);
  };

  return (
    <div className={cx("flex flex-col", compact ? "h-full" : "min-h-[60vh]")}>
      <div className="flex-1 space-y-8 overflow-y-auto pb-4" aria-live="polite" aria-busy={busy}>
        {turns.length === 0 && (
          <div>
            <p className="logbook mb-4 text-muted">
              Ask about this ship’s noon reports, performance, emissions or the example charter-party documents. Every
              number in an answer comes from Sparks’ data or analysis, and you can see how it was found.
            </p>
            <ul className="flex flex-wrap gap-2" aria-label="Suggested questions">
              {SUGGESTED.map((s) => (
                <li key={s}>
                  <button
                    type="button"
                    onClick={() => send(s)}
                    className="press glass-strong rounded-[10px] px-3 py-1.5 text-left text-sm hover:border-contour"
                  >
                    {s}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {turns.map((t) => (
          <TurnView key={t.id} t={t} />
        ))}
        <div ref={endRef} />
      </div>
      <form
        className="sticky bottom-0 flex items-end gap-2 border-t border-hairline bg-[var(--glass-bg-strong)] pt-3 backdrop-blur-md"
        onSubmit={(e) => {
          e.preventDefault();
          send(input);
        }}
      >
        <label htmlFor="ask-input" className="sr-only">
          Your question
        </label>
        <textarea
          id="ask-input"
          ref={inputRef}
          value={input}
          rows={2}
          maxLength={1000}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send(input);
            }
          }}
          placeholder="Ask about voyages, fuel, data errors or the charter party…"
          className="glass-field min-h-[44px] flex-1 resize-none px-3 py-2 text-base placeholder:text-muted"
        />
        {busy ? (
          <Button onClick={stop} aria-label="Stop answering">
            <Square size={14} aria-hidden /> Stop
          </Button>
        ) : (
          <Button type="submit" variant="primary" disabled={!input.trim()} aria-label="Send question">
            <Send size={14} aria-hidden /> Ask
          </Button>
        )}
      </form>
    </div>
  );
}

function TurnView({ t }: { t: Turn }) {
  const [open, setOpen] = useState(false);
  const heading = [t.context?.date ? longDate(t.context.date) : null, t.context?.voyage ? `Voyage ${t.context.voyage}` : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <article className="space-y-2">
      <p className="text-sm font-medium text-muted">
        <span className="sr-only">You asked: </span>
        {t.question}
      </p>
      <div className="border-l-2 border-hairline pl-4">
        <h3 className="num mb-1 text-sm font-semibold">{heading || "Log entry"}</h3>
        {t.status && !t.answer && (
          <p className="text-sm text-muted" role="status">
            <span className="mr-2 inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-accent align-middle" aria-hidden />
            {t.status}
          </p>
        )}
        {t.answer && <p className="logbook whitespace-pre-wrap text-[17px]">{t.answer}</p>}
        {t.error && <Notice tone="error">{t.error}</Notice>}
        {t.citations.length > 0 && t.done && (
          <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted" aria-label="Sources">
            {t.citations.map((c) => (
              <li key={c.doc + c.section} className="inline-flex items-center gap-1">
                <FileText size={13} aria-hidden /> {c.doc}, {c.section}
              </li>
            ))}
          </ul>
        )}
        {t.checkNote && (
          <p className="mt-2 text-sm">
            <strong className="font-semibold">Check before using:</strong> {t.checkNote.replace(/^Check before using:\s*/, "")}
          </p>
        )}
        {t.grounding && !t.grounding.ok && (
          <p className="mt-2 inline-flex items-center gap-1.5 text-sm text-warning">
            <AlertTriangle size={14} aria-hidden />
            Some numbers couldn’t be matched to the data ({t.grounding.violations.join(", ")}). Verify before using.
          </p>
        )}
        {t.done && !t.refused && (t.steps.length > 0 || t.grounding) && (
          <div className="mt-3">
            <Button variant="ghost" className="!px-0" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
              <Wrench size={13} aria-hidden /> {open ? "Hide working" : "Show working"}
              <ChevronDown size={13} aria-hidden className={cx("transition-transform", open && "rotate-180")} />
            </Button>
            {open && <Working t={t} />}
          </div>
        )}
      </div>
    </article>
  );
}

function Working({ t }: { t: Turn }) {
  return (
    <div className="mt-2 space-y-3 rounded-[10px] border border-hairline bg-ink/[0.03] p-3 text-sm">
      {t.steps.length === 0 && <p className="text-muted">No tools were called.</p>}
      <ol className="space-y-3">
        {t.steps.map((s, i) => (
          <li key={i}>
            <div className="font-medium">
              {i + 1}. {s.label} <code className="text-xs text-muted">{s.name}({Object.keys(s.args).length ? JSON.stringify(s.args) : ""})</code>
            </div>
            <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md bg-ink/[0.04] p-2 text-xs leading-snug">
              {JSON.stringify(s.result, null, 1)}
            </pre>
          </li>
        ))}
      </ol>
      {t.grounding && (
        <p className="text-muted">
          Grounding check: {t.grounding.checked} number{t.grounding.checked === 1 ? "" : "s"} checked against tool results,{" "}
          {t.grounding.violations.length} unmatched{t.grounding.reprompted ? " (answer was rewritten once)" : ""}.
        </p>
      )}
      {t.stats && (
        <p className="num text-muted">
          {String(t.stats.model)} · prompt {String(t.stats.prompt_version)} · {String(t.stats.total_s)} s
          {t.stats.tokens_per_s ? ` · ${String(t.stats.tokens_per_s)} tokens/s` : ""}
        </p>
      )}
    </div>
  );
}
