"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { PublishProposal } from "@/lib/api";

/** Customer review queue for FDE draft proposals. */
export function PublishProposalList({
  tenant,
  project,
  projectId,
  proposals,
}: {
  tenant: string;
  project: string;
  projectId: string;
  proposals: PublishProposal[];
}) {
  const router = useRouter();
  const [note, setNote] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function decide(id: string, decision: "approve" | "reject") {
    setBusy(id);
    setError(null);
    const result = await apiPost(
      `v1/projects/${projectId}/ontology/publish-proposals/${id}/${decision}`,
      { note: note[id]?.trim() || undefined },
    );
    setBusy(null);
    if (!result.ok) {
      setError(`${decision === "approve" ? "批准" : "驳回"}失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    router.refresh();
  }

  if (proposals.length === 0) {
    return <p className="mt-3 text-sm text-ink/50">当前没有待客户发布的提案。</p>;
  }

  return (
    <div className="mt-4 space-y-4">
      {error ? <p className="text-xs text-rose-700">{error}</p> : null}
      {proposals.map((proposal) => (
        <div key={proposal.id} className="rounded-xl border border-ink/10 bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="font-mono text-[11px] text-ink/45">{proposal.id}</p>
              <p className="mt-1 text-sm font-semibold">
                由 {proposal.submittedBy} 提交 · draft r{proposal.draftRevision}
                {proposal.submittedByActorType === "fde_support" ? " · 支持授权模式" : ""}
              </p>
            </div>
            <span
              className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                proposal.status === "pending"
                  ? "bg-amber-100 text-amber-800"
                  : proposal.status === "approved"
                    ? "bg-emerald-100 text-emerald-700"
                    : "bg-rose-100 text-rose-700"
              }`}
            >
              {proposal.status === "pending"
                ? "待审批"
                : proposal.status === "approved"
                  ? "已发布"
                  : "已驳回"}
            </span>
          </div>
          {proposal.note ? (
            <p className="mt-2 text-xs leading-5 text-ink/60">提交说明：{proposal.note}</p>
          ) : null}
          <p className="mt-2 text-xs text-ink/55">
            变更摘要：{JSON.stringify(proposal.changeSummary.summary)}
          </p>
          {proposal.changeSummary.changes.length > 0 ? (
            <ul className="mt-2 max-h-32 overflow-auto space-y-1 text-[11px] text-ink/50">
              {proposal.changeSummary.changes.slice(0, 20).map((change, index) => (
                <li key={`${change.apiName}-${index}`} className="font-mono">
                  {change.changeType} · {change.kind} · {change.apiName}
                </li>
              ))}
            </ul>
          ) : null}
          {proposal.publishedVersion ? (
            <p className="mt-2 text-xs text-emerald-700">
              已发布为 v{proposal.publishedVersion}
            </p>
          ) : null}
          {proposal.status === "pending" ? (
            <div className="mt-3 flex flex-wrap gap-2">
              <input
                value={note[proposal.id] ?? ""}
                onChange={(event) =>
                  setNote((current) => ({ ...current, [proposal.id]: event.target.value }))
                }
                placeholder="审批意见（可选）"
                className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
              />
              <button
                type="button"
                onClick={() => void decide(proposal.id, "approve")}
                disabled={busy === proposal.id}
                className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40"
              >
                {busy === proposal.id ? "处理中…" : "批准并发布"}
              </button>
              <button
                type="button"
                onClick={() => void decide(proposal.id, "reject")}
                disabled={busy === proposal.id}
                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 disabled:opacity-40"
              >
                驳回
              </button>
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}
