"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { rollbackVersionAction } from "@/app/w/[tenant]/p/[project]/ontology/versions/actions";
import { Badge, StatusBadge } from "@/components/ontology/ui";
import type { VersionSummary } from "@/lib/api";
import { formatChangeSummary, formatDateTime } from "@/lib/format";
import type { RollbackVersionResult } from "@/lib/ontology-versions";

type VersionHistoryProps = {
  tenant: string;
  project: string;
  versions: VersionSummary[];
  draftRevision: number | null;
};

export function VersionHistory({
  tenant,
  project,
  versions,
  draftRevision,
}: VersionHistoryProps) {
  const timezone = useTimezone();
  const router = useRouter();
  const [result, setResult] = useState<RollbackVersionResult | null>(null);
  const [pendingVersion, setPendingVersion] = useState<number | null>(null);
  const [isPending, startTransition] = useTransition();
  const busy = isPending || pendingVersion !== null;

  function rollback(version: VersionSummary) {
    const currentDraft = draftRevision === null
      ? "当前没有 draft，回滚会创建一个新的 draft"
      : `当前 draft revision ${draftRevision} 会被历史版本覆盖`;
    if (
      !window.confirm(
        `回滚到 v${version.version}？${currentDraft}；回滚后仍可编辑并发布。`,
      )
    ) {
      return;
    }
    setPendingVersion(version.version);
    setResult(null);
    startTransition(async () => {
      try {
        const next = await rollbackVersionAction({
          tenant,
          project,
          version: version.version,
          revision: draftRevision,
        });
        setResult(next);
        if (next.ok) {
          router.refresh();
        }
      } catch (error) {
        setResult({
          ok: false,
          code: "ACTION_FAILED",
          message: error instanceof Error ? error.message : "回滚失败，请重试。",
        });
      } finally {
        setPendingVersion(null);
      }
    });
  }

  const editorPath = `/w/${tenant}/p/${project}/ontology/editor`;

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs leading-5 text-amber-950">
        <span className="font-semibold">回滚语义：</span>
        选择已发布版本会把它复制到当前 draft，不会直接改变 published 版本；确认内容后需要再次发布。
        回滚使用当前的 If-Match revision，冲突时请刷新版本页。
      </div>

      {result ? (
        <section
          aria-live="polite"
          className={`rounded-2xl border px-4 py-3 text-sm shadow-sm ${
            result.ok
              ? "border-emerald-200 bg-emerald-50 text-emerald-900"
              : result.conflict
                ? "border-amber-200 bg-amber-50 text-amber-900"
                : "border-rose-200 bg-rose-50 text-rose-900"
          }`}
        >
          <div className="flex flex-wrap items-center gap-2">
            <Badge
              tone={
                result.ok
                  ? "success"
                  : result.conflict
                    ? "warning"
                    : "danger"
              }
            >
              {result.ok ? "OK" : "ERROR"}
            </Badge>
            {result.code ? (
              <span className="font-mono text-[0.72rem] opacity-70">{result.code}</span>
            ) : null}
            {result.requestId ? (
              <span className="ml-auto max-w-full truncate font-mono text-[0.68rem] opacity-45">
                request {result.requestId}
              </span>
            ) : null}
          </div>
          <p className="mt-2 leading-6">{result.message}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {result.conflict ? (
              <button
                type="button"
                onClick={() => {
                  setResult(null);
                  router.refresh();
                }}
                className="rounded-lg bg-amber-900 px-3 py-2 text-xs font-semibold text-white"
              >
                刷新版本页
              </button>
            ) : null}
            {result.ok ? (
              <Link
                href={editorPath}
                className="rounded-lg bg-emerald-900 px-3 py-2 text-xs font-semibold text-white"
              >
                继续编辑 draft
              </Link>
            ) : null}
          </div>
        </section>
      ) : null}

      <div className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[960px] text-left text-sm">
            <thead className="bg-ink/[0.02] text-xs uppercase tracking-[0.14em] text-ink/40">
              <tr>
                <th className="px-5 py-4 font-medium">版本</th>
                <th className="px-5 py-4 font-medium">状态</th>
                <th className="px-5 py-4 font-medium">Revision</th>
                <th className="px-5 py-4 font-medium">创建时间</th>
                <th className="px-5 py-4 font-medium">发布时间</th>
                <th className="px-5 py-4 font-medium">变更摘要</th>
                <th className="px-5 py-4 font-medium">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {versions.map((version) => (
                <tr key={version.id} className="align-top">
                  <td className="px-5 py-4 font-semibold">v{version.version}</td>
                  <td className="px-5 py-4">
                    <StatusBadge status={version.status} />
                  </td>
                  <td className="px-5 py-4 font-mono text-xs text-ink/60">
                    {version.revision}
                  </td>
                  <td className="px-5 py-4 text-xs text-ink/55">
                    {formatDateTime(version.createdAt, timezone)}
                  </td>
                  <td className="px-5 py-4 text-xs text-ink/55">
                    {formatDateTime(version.publishedAt, timezone)}
                  </td>
                  <td className="max-w-md px-5 py-4 text-xs leading-5 text-ink/55">
                    {formatChangeSummary(version.changeSummary)}
                  </td>
                  <td className="px-5 py-4 text-xs">
                    {version.status === "published" ? (
                      <button
                        type="button"
                        onClick={() => rollback(version)}
                        disabled={busy}
                        className="whitespace-nowrap rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 font-semibold text-ink hover:bg-ink/5 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        {pendingVersion === version.version ? "回滚中…" : `回滚到 v${version.version}`}
                      </button>
                    ) : version.status === "draft" ? (
                      <span className="text-ink/40">当前草稿</span>
                    ) : (
                      <span className="text-ink/35">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}