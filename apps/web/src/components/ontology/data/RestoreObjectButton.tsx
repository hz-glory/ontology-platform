"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { restoreObjectEntryAction } from "@/app/w/[tenant]/p/[project]/ontology/data/actions";
import { Badge } from "@/components/ontology/ui";

type RestoreObjectButtonProps = {
  tenant: string;
  project: string;
  objectType: string;
  primaryKey: string;
  objectLabel: string;
  revision: number;
};

export function RestoreObjectButton({
  tenant,
  project,
  objectType,
  primaryKey,
  objectLabel,
  revision,
}: RestoreObjectButtonProps) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null);

  async function restore() {
    if (!window.confirm(`恢复已归档对象「${objectLabel}」？主键 ${primaryKey}。`)) {
      return;
    }
    setPending(true);
    setFailure(null);
    try {
      const result = await restoreObjectEntryAction({
        tenant,
        project,
        objectType,
        primaryKey,
        revision,
        idempotencyKey: crypto.randomUUID(),
      });
      if (result.ok) {
        router.refresh();
        return;
      }
      setFailure({ code: result.code, message: result.message });
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col items-start gap-1">
      <button
        type="button"
        onClick={restore}
        disabled={pending}
        className="whitespace-nowrap rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100 disabled:opacity-50"
      >
        {pending ? "恢复中…" : "恢复"}
      </button>
      {failure ? (
        <p className="flex items-center gap-1 text-[11px] text-rose-600">
          <Badge tone="danger">{failure.code}</Badge>
          {failure.message}
        </p>
      ) : null}
    </div>
  );
}
