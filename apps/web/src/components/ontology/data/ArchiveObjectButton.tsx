"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { archiveObjectEntryAction } from "@/app/w/[tenant]/p/[project]/ontology/data/actions";
import { Badge } from "@/components/ontology/ui";

type ArchiveObjectButtonProps = {
  tenant: string;
  project: string;
  basePath: string;
  objectType: string;
  primaryKey: string;
  revision: number;
  objectLabel: string;
};

export function ArchiveObjectButton({
  tenant,
  project,
  basePath,
  objectType,
  primaryKey,
  revision,
  objectLabel,
}: ArchiveObjectButtonProps) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null);

  async function archive() {
    if (
      !window.confirm(
        `确认归档 ${objectLabel}「${primaryKey}」？归档后默认列表不再显示，但审计记录会保留。`,
      )
    ) {
      return;
    }
    setPending(true);
    setFailure(null);
    try {
      const result = await archiveObjectEntryAction({
        tenant,
        project,
        objectType,
        primaryKey,
        revision,
        idempotencyKey: crypto.randomUUID(),
      });
      if (result.ok) {
        router.push(`${basePath}/data/${encodeURIComponent(objectType)}`);
        router.refresh();
        return;
      }
      setFailure({ code: result.code, message: result.message });
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col items-end gap-2">
      <button
        type="button"
        onClick={archive}
        disabled={pending}
        className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
      >
        {pending ? "归档中…" : "归档对象"}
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
