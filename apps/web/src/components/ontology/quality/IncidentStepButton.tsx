"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import {
  executeActionEntryAction,
  previewActionEntryAction,
} from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";
import { Badge } from "@/components/ontology/ui";
import type { ActionExecution, ActionPreview } from "@/lib/api";

export function IncidentStepButton({
  tenant,
  project,
  basePath,
  actionType,
  parameters,
  label,
  disabled = false,
  onDone,
}: {
  tenant: string;
  project: string;
  basePath: string;
  actionType: string;
  parameters: Record<string, unknown>;
  label: string;
  disabled?: boolean;
  onDone?: () => void;
}) {
  const router = useRouter();
  const [preview, setPreview] = useState<ActionPreview | null>(null);
  const [execution, setExecution] = useState<ActionExecution | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const preflight = await previewActionEntryAction({ tenant, project, actionType, parameters });
      if (!preflight.ok) throw new Error(preflight.message);
      setPreview(preflight.data);
      const result = await executeActionEntryAction({
        tenant,
        project,
        actionType,
        parameters,
        idempotencyKey: crypto.randomUUID(),
      });
      if (!result.ok) throw new Error(result.message);
      setExecution(result.data);
      onDone?.();
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "动作执行失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-start gap-2">
      <button
        type="button"
        disabled={busy || disabled}
        onClick={() => void run()}
        className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:opacity-40"
      >
        {busy ? "处理中…" : label}
      </button>
      {preview?.approval ? (
        <span className="text-[10px] text-amber-700">
          需 {preview.approval.stages?.length ?? 1} 级审批后写入
        </span>
      ) : null}
      {execution ? (
        <span className="flex flex-wrap items-center gap-1 text-[10px] text-ink/55">
          <Badge tone={execution.status === "succeeded" ? "success" : "warning"}>
            {execution.status}
          </Badge>
          <a
            href={`${basePath}/actions/executions/${execution.id}`}
            className="text-accent underline-offset-2 hover:underline"
          >
            查看执行
          </a>
        </span>
      ) : null}
      {error ? <span className="text-[10px] text-rose-600">{error}</span> : null}
    </div>
  );
}
