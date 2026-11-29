"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { Badge } from "@/components/ontology/ui";

type RevertPlan = {
  executionId: string;
  actionType: string;
  objects: Array<{ action: string; objectType: string; primaryKey: string }>;
  links: Array<{ action: string; linkType: string }>;
  conflicts: Array<{
    objectType: string;
    primaryKey: string;
    reason: string;
    expectedRevision?: number;
    actualRevision?: number;
  }>;
  canRevert: boolean;
  note: string;
};

type RevertButtonProps = {
  projectId: string;
  executionId: string;
  status: string;
  revertedByExecutionId: string | null;
};

export function RevertButton({
  projectId,
  executionId,
  status,
  revertedByExecutionId,
}: RevertButtonProps) {
  const router = useRouter();
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/action-executions/${encodeURIComponent(executionId)}`;

  const [plan, setPlan] = useState<RevertPlan | null>(null);
  const [reason, setReason] = useState("");
  const [force, setForce] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (status !== "succeeded" || revertedByExecutionId) return;
    let cancelled = false;
    fetch(`${base}/revert-plan`, { cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) return null;
        return (await response.json()) as RevertPlan;
      })
      .then((value) => {
        if (!cancelled) setPlan(value);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [base, status, revertedByExecutionId]);

  if (revertedByExecutionId) {
    return (
      <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3">
        <p className="text-xs font-semibold text-emerald-800">该执行已撤销</p>
        <a
          href={`${base.split("/action-executions")[0]}/action-executions/${revertedByExecutionId}`}
          className="mt-1 block font-mono text-[11px] text-emerald-700 underline-offset-2 hover:underline"
        >
          查看撤销执行 {revertedByExecutionId}
        </a>
      </div>
    );
  }

  if (status !== "succeeded") {
    return (
      <p className="mt-3 text-sm text-ink/50">
        只有成功执行（succeeded）才能撤销；当前状态为 {status}。
      </p>
    );
  }

  async function revert() {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`${base}/revert`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": crypto.randomUUID(),
        },
        body: JSON.stringify({
          reason: reason.trim() || null,
          force,
        }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { code?: string; message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `撤销失败（HTTP ${response.status}）`);
      }
      const result = (await response.json()) as { id: string };
      router.push(`${base.split("/action-executions")[0]}/action-executions/${result.id}`);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "撤销失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-4 space-y-3 border-t border-ink/10 pt-4">
      <div>
        <p className="text-xs font-semibold text-ink/60">通用撤销</p>
        <p className="mt-1 text-[11px] leading-5 text-ink/45">
          按执行前快照恢复对象与关系，生成一条新的受审计执行。已投递的外部副作用不会自动撤回。
        </p>
      </div>

      {plan ? (
        <div className="rounded-xl border border-ink/10 bg-paper/50 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={plan.canRevert ? "success" : "warning"}>
              {plan.canRevert ? "可撤销" : "存在冲突"}
            </Badge>
            <span className="text-[11px] text-ink/55">
              {plan.objects.length} 个对象 · {plan.links.length} 条关系
            </span>
          </div>
          {plan.conflicts.length > 0 ? (
            <ul className="mt-2 space-y-1">
              {plan.conflicts.map((conflict, index) => (
                <li key={index} className="text-[10px] leading-4 text-amber-700">
                  {conflict.objectType}/{conflict.primaryKey}：{conflict.reason}
                  {conflict.actualRevision !== undefined
                    ? `（期望 r${conflict.expectedRevision}，实际 r${conflict.actualRevision}）`
                    : ""}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : (
        <p className="text-[11px] text-ink/40">正在生成撤销计划…</p>
      )}

      <input
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        placeholder="撤销原因（可选）"
        maxLength={2048}
        className="w-full rounded-lg border border-ink/15 px-3 py-2 text-sm"
      />
      <label className="flex items-center gap-2 text-[11px] text-ink/55">
        <input
          type="checkbox"
          checked={force}
          onChange={(event) => setForce(event.target.checked)}
        />
        强制撤销（覆盖执行后发生的修改）
      </label>
      {error ? (
        <p className="flex items-center gap-1.5 text-xs text-rose-600">
          <Badge tone="danger">ERROR</Badge>
          {error}
        </p>
      ) : null}
      <button
        type="button"
        onClick={() => void revert()}
        disabled={busy || !plan}
        className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-40"
      >
        {busy ? "撤销中…" : "撤销该执行"}
      </button>
    </div>
  );
}
