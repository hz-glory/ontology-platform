import Link from "next/link";
import type { ReactNode } from "react";

type AuthCardProps = {
  title: string;
  subtitle: string;
  children: ReactNode;
  footer?: ReactNode;
};

/**
 * Shared layout shell for the auth pages (E4-T8).
 */
export function AuthCard({ title, subtitle, children, footer }: AuthCardProps) {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-md flex-col justify-center px-6 py-16">
      <div>
        <Link
          href="/"
          className="text-sm font-medium uppercase tracking-[0.25em] text-accent"
        >
          Ontology Delivery Platform
        </Link>
        <h1 className="mt-3 text-3xl font-semibold tracking-tight">{title}</h1>
        <p className="mt-2 text-sm leading-6 text-ink/60">{subtitle}</p>
      </div>
      <div className="mt-8 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
        {children}
      </div>
      {footer ? <div className="mt-6 text-sm text-ink/60">{footer}</div> : null}
    </main>
  );
}

export const authInputClass =
  "mt-1 w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm text-ink outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20";

export const authLabelClass = "block text-xs font-semibold text-ink/70";

export const authButtonClass =
  "mt-4 w-full rounded-lg bg-ink px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:cursor-not-allowed disabled:opacity-50";

export const authErrorClass =
  "rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700";

export const authNoticeClass =
  "rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700";
