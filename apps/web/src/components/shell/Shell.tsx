"use client";

import Image from "next/image";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, Database, FlaskConical, Gauge, Inbox, LayoutDashboard, Leaf, MessageSquareText, Rows3, Ship as ShipIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { useAsk } from "@/app/providers";
import { AskSheet } from "@/components/assistant/AskSheet";
import { cx } from "@/components/ui";
import { get, type Health, type Ship } from "@/lib/api";

const NAV = [
  { href: "/", label: "Overview", Icon: LayoutDashboard },
  { href: "/inbox", label: "Inbox", Icon: Inbox },
  { href: "/reports", label: "Reports", Icon: Rows3 },
  { href: "/performance", label: "Performance", Icon: Gauge },
  { href: "/emissions", label: "Emissions", Icon: Leaf },
  { href: "/assistant", label: "Assistant", Icon: MessageSquareText },
  { href: "/real", label: "Real ships", Icon: ShipIcon },
  { href: "/evals", label: "Evals", Icon: FlaskConical },
  { href: "/data", label: "Data", Icon: Database },
  { href: "/about", label: "About", Icon: BookOpen },
];

function Mark() {
  // Albie the albatross (docs/brand)
  return <Image src="/sparks-mark.svg" width={30} height={30} alt="" aria-hidden unoptimized className="shrink-0" />;
}

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const { openAsk } = useAsk();
  const ship = useQuery({ queryKey: ["ship"], queryFn: () => get<Ship>("/api/ship") });
  const health = useQuery({ queryKey: ["health"], queryFn: () => get<Health>("/api/health"), refetchInterval: 30_000 });
  const isActive = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));
  const llmOk = health.data?.llm.running;

  return (
    <div className="flex min-h-[100dvh]">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded-[10px] focus:bg-raised focus:px-3 focus:py-2">
        Skip to content
      </a>
      <div className="sticky top-0 hidden h-[100dvh] w-60 shrink-0 p-3 md:block">
        <nav aria-label="Main" className="glass flex h-full flex-col rounded-[var(--radius-panel)] px-3 py-5">
          <Link href="/" className="mb-7 flex items-center gap-2.5 px-2">
            <Mark />
            <span className="display text-lg font-semibold tracking-tight">Sparks</span>
          </Link>
          <ul className="space-y-0.5">
            {NAV.map(({ href, label, Icon }) => (
              <li key={href}>
                <Link
                  href={href}
                  aria-current={isActive(href) ? "page" : undefined}
                  className={cx(
                    "press flex items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-sm",
                    isActive(href)
                      ? "bg-[var(--glass-bg-strong)] font-semibold text-ink shadow-[inset_0_1px_0_oklch(100%_0_0/0.25)] ring-1 ring-[var(--glass-border)]"
                      : "text-muted hover:bg-ink/[0.04] hover:text-ink",
                  )}
                >
                  <Icon size={16} strokeWidth={1.75} aria-hidden className={isActive(href) ? "text-accent" : undefined} />
                  {label}
                </Link>
              </li>
            ))}
          </ul>
          <div className="mt-auto space-y-1 px-2 text-xs text-muted">
            <p className="flex min-w-0 items-center gap-1.5" title={llmOk ? `Local model: ${health.data?.llm.model}` : undefined}>
              {/* real state: local model availability */}
              <span aria-hidden className={cx("inline-block h-1.5 w-1.5 shrink-0 rounded-full", llmOk ? "bg-ok" : "bg-warning")} />
              <span className="truncate">
                {health.isLoading ? "Checking model…" : llmOk ? <>Model <span className="font-mono">{health.data?.llm.model}</span></> : "Local model offline"}
              </span>
            </p>
            <p>Synthetic data, fictional ship</p>
          </div>
        </nav>
      </div>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 px-3 pt-3 md:pl-0 md:pr-6">
          <div className="glass-strong flex items-center gap-3 rounded-[var(--radius-panel)] border px-4 py-2.5">
            <Link href="/" className="flex items-center gap-2 md:hidden">
              <Mark />
              <span className="sr-only">Sparks</span>
            </Link>
            <p className="num min-w-0 truncate text-sm">
              <span className="font-semibold">{ship.data?.name ?? "MV Straits Pioneer"}</span>
              {ship.data && (
                <span className="text-muted">
                  {"  "}
                  {ship.data.type}, {ship.data.voyages} voyages over {ship.data.days} days
                </span>
              )}
            </p>
            <button
              type="button"
              onClick={() => openAsk()}
              className="press ml-auto inline-flex items-center gap-1.5 whitespace-nowrap rounded-[10px] bg-ink px-3 py-1.5 text-sm font-medium text-paper shadow-sm hover:opacity-90"
            >
              <MessageSquareText size={15} strokeWidth={1.75} aria-hidden />
              Ask
            </button>
          </div>
          {health.data && !llmOk && (
            <div role="status" className="glass-strong mt-2 rounded-[10px] px-4 py-2 text-sm">
              {health.data.llm.message ?? "The local model isn't running."} The dashboard still works from cached results.
            </div>
          )}
        </header>
        <main id="main" className="enter w-full max-w-[1400px] flex-1 px-3 pb-24 pt-5 md:pb-12 md:pl-0 md:pr-6">
          {children}
        </main>
      </div>

      <nav aria-label="Main" className="glass-strong fixed inset-x-2 bottom-2 z-30 flex justify-around rounded-[var(--radius-panel)] py-1.5 md:hidden">
        {NAV.slice(0, 6).map(({ href, label, Icon }) => (
          <Link
            key={href}
            href={href}
            aria-current={isActive(href) ? "page" : undefined}
            className={cx("flex flex-col items-center px-1 text-[11px]", isActive(href) ? "font-semibold text-ink" : "text-muted")}
          >
            <Icon size={18} strokeWidth={1.75} aria-hidden className={isActive(href) ? "text-accent" : undefined} />
            {label}
          </Link>
        ))}
      </nav>
      <AskSheet />
    </div>
  );
}
