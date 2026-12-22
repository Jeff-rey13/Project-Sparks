"use client";

import clsx from "clsx";
import { AlertTriangle, CheckCircle2, XOctagon } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { Status } from "@/lib/api";
import { AlertGlass } from "@/components/glass/ui/alert-glass";
import { BadgeGlass } from "@/components/glass/ui/badge-glass";
import { ButtonGlass } from "@/components/glass/ui/button-glass";
import { CardGlassAction, CardGlassContent, CardGlassHeader, CardGlassRoot, CardGlassTitle } from "@/components/glass/ui/card-glass";
import { SkeletonGlass } from "@/components/glass/ui/skeleton-glass";

export function cx(...a: Parameters<typeof clsx>) {
  return clsx(...a);
}

const STATUS = {
  ok: { Icon: CheckCircle2, label: "OK", cls: "text-ok", badge: "success" },
  warning: { Icon: AlertTriangle, label: "Warning", cls: "text-warning", badge: "warning" },
  error: { Icon: XOctagon, label: "Error", cls: "text-error", badge: "destructive" },
} as const;

/** Report status. Full form is a glass badge; `compact` is the bare icon for dense rows. */
export function StatusChip({ status, compact = false }: { status: Status; compact?: boolean }) {
  const s = STATUS[status];
  if (compact) {
    return (
      <span className={cx("inline-flex items-center", s.cls)}>
        <s.Icon size={14} aria-hidden strokeWidth={2.2} />
        <span className="sr-only">{s.label}</span>
      </span>
    );
  }
  return (
    <BadgeGlass variant={s.badge} size="lg">
      <s.Icon size={13} aria-hidden strokeWidth={2.2} />
      {s.label}
    </BadgeGlass>
  );
}

/** Panel built on the glass library's CardGlass. `dense` uses the stronger frost for tables and long text. */
export function Panel({
  title,
  action,
  children,
  className,
  id,
  dense = false,
}: {
  title?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  id?: string;
  dense?: boolean;
}) {
  const titleId = id && title ? `${id}-title` : undefined;
  return (
    <CardGlassRoot
      id={id}
      role={titleId ? "region" : undefined}
      aria-labelledby={titleId}
      intensity={dense ? "strong" : "medium"}
      className={cx("gap-0 rounded-[var(--radius-panel)] py-0", className)}
    >
      {(title || action) && (
        <CardGlassHeader className="flex items-center justify-between gap-4 border-b border-hairline px-5 py-3.5 [.border-b]:pb-3.5">
          {title && (
            <CardGlassTitle id={titleId} role="heading" aria-level={2} className="text-[15px] leading-normal tracking-tight">
              {title}
            </CardGlassTitle>
          )}
          {action && <CardGlassAction className="col-auto row-auto self-center">{action}</CardGlassAction>}
        </CardGlassHeader>
      )}
      <CardGlassContent className="p-5">{children}</CardGlassContent>
    </CardGlassRoot>
  );
}

export function Stat({ label, value, sub, accent = false }: { label: ReactNode; value: ReactNode; sub?: ReactNode; accent?: boolean }) {
  return (
    <div>
      <div className="text-sm text-muted">{label}</div>
      <div className={cx("num display mt-0.5 text-2xl font-semibold leading-tight", accent && "text-accent")}>{value}</div>
      {sub && <div className="mt-0.5 text-sm text-muted">{sub}</div>}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <SkeletonGlass aria-hidden className={cx("rounded-md", className)} />;
}

export function Notice({ tone = "info", children }: { tone?: "info" | "error" | "warning"; children: ReactNode }) {
  return (
    <AlertGlass
      role={tone === "error" ? "alert" : "status"}
      variant={tone === "error" ? "destructive" : tone === "warning" ? "warning" : "default"}
      className="min-w-0 max-w-none text-sm"
    >
      {children}
    </AlertGlass>
  );
}

const BUTTON_VARIANT = { primary: "default", secondary: "secondary", ghost: "ghost" } as const;

/** Sparks' button API on top of the glass library's ButtonGlass. */
export function Button({
  children,
  onClick,
  variant = "secondary",
  disabled,
  type = "button",
  className,
  ...rest
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "primary" | "secondary" | "ghost";
  disabled?: boolean;
  type?: "button" | "submit";
  className?: string;
  "aria-label"?: string;
  "aria-pressed"?: boolean;
  "aria-expanded"?: boolean;
}) {
  return (
    <ButtonGlass
      type={type}
      onClick={onClick}
      disabled={disabled}
      variant={BUTTON_VARIANT[variant]}
      size="sm"
      className={cx("whitespace-nowrap", className)}
      {...rest}
    >
      {children}
    </ButtonGlass>
  );
}

/** Wraps a chart with an accessible "View as table" toggle. */
export function ChartFrame({
  title,
  description,
  children,
  table,
  legend,
  className,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
  table: { columns: string[]; rows: (string | number)[][] };
  legend?: ReactNode;
  className?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <Panel
      className={className}
      title={title}
      action={
        <Button variant="ghost" onClick={() => setAsTable((v) => !v)} aria-pressed={asTable}>
          {asTable ? "View as chart" : "View as table"}
        </Button>
      }
    >
      {description && <p className="-mt-1 mb-3 text-sm text-muted">{description}</p>}
      {legend && !asTable && <div className="mb-2">{legend}</div>}
      {asTable ? (
        <div className="max-h-80 overflow-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">{title}</caption>
            <thead className="glass-strong sticky top-0 text-left text-muted">
              <tr>
                {table.columns.map((c) => (
                  <th key={c} scope="col" className="border-b border-hairline py-1.5 pr-4 font-medium">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i} className="border-b border-hairline/60">
                  {r.map((v, j) => (
                    <td key={j} className="py-1 pr-4">
                      {v}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        children
      )}
    </Panel>
  );
}

export function LegendItem({ color, label, dashed = false, shape = "line" }: { color: string; label: string; dashed?: boolean; shape?: "line" | "dot" }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-muted">
      {shape === "line" ? (
        <svg width="18" height="8" aria-hidden>
          <line x1="0" y1="4" x2="18" y2="4" stroke={color} strokeWidth="2" strokeDasharray={dashed ? "4 3" : undefined} />
        </svg>
      ) : (
        <svg width="10" height="10" aria-hidden>
          <circle cx="5" cy="5" r="4" fill={color} />
        </svg>
      )}
      {label}
    </span>
  );
}

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <h1 className="display text-2xl font-semibold tracking-tight md:text-3xl">{title}</h1>
      {children}
    </div>
  );
}
