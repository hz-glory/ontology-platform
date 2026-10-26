"use client";

import Link from "next/link";

export default function OntologyError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="rounded-3xl border border-rose-200 bg-white p-8 shadow-sm">
      <p className="text-xs font-semibold uppercase tracking-[0.22em] text-rose-700">
        Ontology request failed
      </p>
      <h2 className="mt-3 text-2xl font-semibold tracking-tight">本体数据加载失败</h2>
      <p className="mt-3 max-w-2xl text-sm leading-6 text-ink/60">
        {error.message || "API 请求失败，请确认 API 和数据库正在运行。"}
      </p>
      {error.digest ? (
        <p className="mt-2 font-mono text-xs text-ink/35">digest: {error.digest}</p>
      ) : null}
      <div className="mt-6 flex flex-wrap gap-3">
        <button
          type="button"
          onClick={reset}
          className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
        >
          重试
        </button>
        <Link
          href="/"
          className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink"
        >
          返回首页
        </Link>
      </div>
    </div>
  );
}
