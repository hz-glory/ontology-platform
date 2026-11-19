import type { ReactNode } from "react";

import { formatStatus } from "@/lib/format";

export type Tone = "neutral" | "accent" | "success" | "warning" | "danger" | "dark";

const badgeTones: Record<Tone, string> = {
  neutral: "border-ink/10 bg-ink/5 text-ink/60",
  accent: "border-accent/20 bg-accent/10 text-accent",
  success: "border-emerald-200 bg-emerald-50 text-emerald-700",
  warning: "border-amber-200 bg-amber-50 text-amber-800",
  danger: "border-rose-200 bg-rose-50 text-rose-700",
  dark: "border-ink bg-ink text-white",
};

export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: Tone;
}) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium ${badgeTones[tone]}`}
    >
      {children}
    </span>
  );
}

export function StatusBadge({ status }: { status?: string }) {
  const tone: Tone =
    status === "published"
      ? "success"
      : status === "draft"
        ? "warning"
        : status === "archived"
          ? "neutral"
          : status === "active"
            ? "success"
            : status === "succeeded" || status === "approved"
              ? "success"
              : status === "pending_approval" || status === "pending"
                ? "warning"
                : status === "queued" || status === "partial"
                  ? "warning"
                  : status === "running"
                  ? "accent"
                  : status === "failed" || status === "rejected"
                    ? "danger"
                    : "neutral";
  return <Badge tone={tone}>{formatStatus(status)}</Badge>;
}

export function PageHeader({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
      <div>
        {eyebrow ? (
          <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
            {eyebrow}
          </p>
        ) : null}
        <h2 className="mt-2 text-2xl font-semibold tracking-tight md:text-3xl">{title}</h2>
        {description ? (
          <p className="mt-2 max-w-3xl text-sm leading-6 text-ink/60">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function Panel({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={`rounded-2xl border border-ink/10 bg-white p-6 shadow-sm ${className}`}>
      {children}
    </div>
  );
}

export function MetricCard({
  label,
  value,
  detail,
  tone = "neutral",
}: {
  label: string;
  value: ReactNode;
  detail?: string;
  tone?: Tone;
}) {
  const valueTone =
    tone === "accent"
      ? "text-accent"
      : tone === "success"
        ? "text-emerald-700"
        : tone === "warning"
          ? "text-amber-700"
          : "text-ink";

  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <p className="text-xs font-semibold uppercase tracking-[0.18em] text-ink/40">{label}</p>
      <p className={`mt-3 text-2xl font-semibold tracking-tight ${valueTone}`}>{value}</p>
      {detail ? <p className="mt-2 text-xs leading-5 text-ink/50">{detail}</p> : null}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <Panel className="border-dashed bg-white/60 text-center">
      <p className="text-base font-semibold">{title}</p>
      <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-ink/60">{description}</p>
      {action ? <div className="mt-5 flex justify-center">{action}</div> : null}
    </Panel>
  );
}

export function InlineCode({ children }: { children: ReactNode }) {
  return (
    <code className="rounded bg-ink/5 px-1.5 py-0.5 font-mono text-[0.82em] text-ink/70">
      {children}
    </code>
  );
}
