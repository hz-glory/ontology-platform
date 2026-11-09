"use client";

import Link from "next/link";

export default function ProjectError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="min-h-screen bg-paper px-6 py-16">
      <div className="mx-auto max-w-2xl rounded-3xl border border-rose-200 bg-white p-8 shadow-sm">
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-rose-700">
          Request failed
        </p>
        <h2 className="mt-3 text-2xl font-semibold tracking-tight">页面加载失败</h2>
        <p className="mt-3 text-sm leading-6 text-ink/60">
          {error.message || "API 请求失败，请确认 API 服务与数据库正在运行。"}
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
    </div>
  );
}
