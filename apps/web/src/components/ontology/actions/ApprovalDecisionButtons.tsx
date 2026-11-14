"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import {
  approveExecutionEntryAction,
  rejectExecutionEntryAction,
} from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";

type ApprovalDecisionButtonsProps = {
  tenant: string;
  project: string;
  executionId: string;
  requestedBy: string;
  riskTier: string | null;
};

const HIGH_RISK_TIERS = new Set(["high", "critical"]);

export function ApprovalDecisionButtons({
  tenant,
  project,
  executionId,
  requestedBy,
  riskTier,
}: ApprovalDecisionButtonsProps) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();
  const [comment, setComment] = useState("");
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null);

  const selfApprovalForbidden =
    riskTier !== null && HIGH_RISK_TIERS.has(riskTier) && requestedBy === "development-owner";

  function decide(decision: "approve" | "reject") {
    setFailure(null);
    startTransition(async () => {
      const input = { tenant, project, executionId, comment: comment || undefined };
      const result =
        decision === "approve"
          ? await approveExecutionEntryAction(input)
          : await rejectExecutionEntryAction(input);
      if (result.ok) {
        setComment("");
        router.refresh();
        return;
      }
      setFailure({ code: result.code, message: result.message });
    });
  }

  if (selfApprovalForbidden) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-700">
        <p className="font-semibold">SELF_APPROVAL_FORBIDDEN</p>
        <p className="mt-1">
          该动作风险等级为「{riskTier}」，申请人（{requestedBy}）与当前审批人相同，不允许自批。
          请由具备审批权限的其他成员在审批箱中处理。
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <input
        type="text"
        value={comment}
        onChange={(event) => setComment(event.target.value)}
        placeholder="审批意见（可选）"
        className="w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs text-ink placeholder:text-ink/30 focus:border-ink/30 focus:outline-none"
      />
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => decide("approve")}
          disabled={isPending}
          className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100 disabled:opacity-50"
        >
          {isPending ? "处理中…" : "批准"}
        </button>
        <button
          type="button"
          onClick={() => decide("reject")}
          disabled={isPending}
          className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
        >
          {isPending ? "处理中…" : "拒绝"}
        </button>
      </div>
      {failure ? (
        <p className="text-xs leading-5 text-rose-600">
          <span className="font-semibold">{failure.code}</span> {failure.message}
        </p>
      ) : null}
    </div>
  );
}
