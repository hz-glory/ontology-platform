"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { compensateExecutionEntryAction } from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";
import type { ActionCompensationEligibility } from "@/lib/api";

type CompensateButtonProps = {
  tenant: string;
  project: string;
  executionId: string;
  eligibility: ActionCompensationEligibility;
};

/** Start the declared compensation action for a succeeded execution. */
export function CompensateButton({
  tenant,
  project,
  executionId,
  eligibility,
}: CompensateButtonProps) {
  const router = useRouter();
  const [reason, setReason] = useState("");
  const [isPending, startTransition] = useTransition();
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null);

  if (!eligibility.available) {
    return (
      <p className="rounded-lg border border-ink/10 bg-ink/[0.02] px-3 py-2 text-xs leading-5 text-ink/50">
        当前不可补偿：{eligibility.reason ?? "动作未声明补偿"}
        {eligibility.action ? `（补偿动作 ${eligibility.action}）` : ""}
      </p>
    );
  }

  function compensate() {
    setFailure(null);
    startTransition(async () => {
      const result = await compensateExecutionEntryAction({
        tenant,
        project,
        executionId,
        reason: reason.trim() || undefined,
      });
      if (!result.ok) {
        setFailure({ code: result.code, message: result.message });
        return;
      }
      router.push(
        `/w/${tenant}/p/${project}/ontology/actions/executions/${result.data.id}`,
      );
      router.refresh();
    });
  }

  return (
    <div className="space-y-2">
      <p className="text-xs leading-5 text-ink/55">
        补偿动作：<span className="font-mono">{eligibility.action}</span>
        {eligibility.window ? ` · 窗口 ${eligibility.window}` : ""}
        {eligibility.expiredAt ? ` · 到期 ${eligibility.expiredAt}` : ""}
      </p>
      <input
        type="text"
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        placeholder={eligibility.reasonRequired ? "补偿原因（必填）" : "补偿原因（可选）"}
        className="w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs text-ink placeholder:text-ink/30 focus:border-ink/30 focus:outline-none"
      />
      <button
        type="button"
        onClick={compensate}
        disabled={isPending || (eligibility.reasonRequired && !reason.trim())}
        className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 transition hover:bg-amber-100 disabled:opacity-40"
      >
        {isPending ? "发起中…" : "发起补偿"}
      </button>
      {failure ? (
        <p className="text-xs leading-5 text-rose-600">
          <span className="font-semibold">{failure.code}</span> {failure.message}
        </p>
      ) : null}
    </div>
  );
}
