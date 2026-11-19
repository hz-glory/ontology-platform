"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { cancelCsvImport } from "@/lib/imports";

/** Poll the server component while an import job is still running. */
export function ImportAutoRefresh({ active }: { active: boolean }) {
  const router = useRouter();

  useEffect(() => {
    if (!active) {
      return;
    }
    const timer = window.setInterval(() => router.refresh(), 3000);
    return () => window.clearInterval(timer);
  }, [active, router]);

  return null;
}

export function ImportCancelButton({
  projectId,
  importId,
  disabled,
}: {
  projectId: string;
  importId: string;
  disabled?: boolean;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function cancel() {
    if (!window.confirm("取消这个导入任务？已完成的行会保留。")) {
      return;
    }
    setBusy(true);
    setError(null);
    const result = await cancelCsvImport(projectId, importId);
    setBusy(false);
    if (!result.ok) {
      setError(`${result.code}: ${result.message}`);
      return;
    }
    router.refresh();
  }

  return (
    <div className="flex flex-col items-end gap-1">
      <button
        type="button"
        onClick={cancel}
        disabled={disabled || busy}
        className="rounded-lg border border-rose-200 bg-white px-3 py-2 text-xs font-semibold text-rose-700 transition hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
      >
        {busy ? "取消中…" : "取消任务"}
      </button>
      {error ? <span className="text-xs text-rose-700">{error}</span> : null}
    </div>
  );
}
