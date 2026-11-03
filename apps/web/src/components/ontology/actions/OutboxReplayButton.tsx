"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";

import { replayExecutionOutboxEventAction } from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";
import { Badge } from "@/components/ontology/ui";

type OutboxReplayButtonProps = {
  tenant: string;
  project: string;
  executionId: string;
  eventId: string;
};

export function OutboxReplayButton({
  tenant,
  project,
  executionId,
  eventId,
}: OutboxReplayButtonProps) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null);

  function replay() {
    setFailure(null);
    startTransition(async () => {
      const result = await replayExecutionOutboxEventAction({
        tenant,
        project,
        executionId,
        eventId,
      });
      if (result.ok) {
        router.refresh();
        return;
      }
      setFailure({ code: result.code, message: result.message });
    });
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <button
        type="button"
        onClick={replay}
        disabled={isPending}
        className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 transition hover:bg-amber-100 disabled:opacity-50"
      >
        {isPending ? "重放中…" : "重放"}
      </button>
      {failure ? (
        <p className="flex items-center gap-1.5 text-xs text-rose-600">
          <Badge tone="danger">{failure.code}</Badge>
          {failure.message}
        </p>
      ) : null}
    </div>
  );
}
