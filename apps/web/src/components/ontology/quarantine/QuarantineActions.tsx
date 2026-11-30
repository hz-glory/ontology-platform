"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { Badge } from "@/components/ontology/ui";

export function QuarantineActions({
  projectId,
  recordId,
}: {
  projectId: string;
  recordId: string;
}) {
  const router = useRouter();
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/quality/quarantine/${encodeURIComponent(recordId)}`;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function act(action: "retry" | "discard") {
    if (
      action === "discard" &&
      !window.confirm("确认丢弃该隔离记录？原始数据将无法通过重试写回。")
    ) {
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(`${base}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          note: action === "discard" ? "discarded from quality workbench" : "retried from quality workbench",
        }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { code?: string; message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `操作失败（HTTP ${response.status}）`);
      }
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex gap-1">
        <button
          type="button"
          disabled={busy}
          onClick={() => void act("retry")}
          className="rounded-lg bg-ink px-2.5 py-1 text-[11px] font-semibold text-white disabled:opacity-40"
        >
          重试写入
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => void act("discard")}
          className="rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] font-semibold text-rose-700 disabled:opacity-40"
        >
          丢弃
        </button>
      </div>
      {error ? (
        <p className="flex items-center gap-1 text-[10px] text-rose-600">
          <Badge tone="danger">ERROR</Badge>
          {error}
        </p>
      ) : null}
    </div>
  );
}
