"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { apiPost } from "@/components/settings/settings-client";

/** Submit the current draft for customer approval instead of publishing it. */
export function SubmitPublishProposalButton({
  tenant,
  project,
  projectId,
}: {
  tenant: string;
  project: string;
  projectId: string;
}) {
  const router = useRouter();
  const [revision, setRevision] = useState<number | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      const response = await fetch(`/api/backend/v1/projects/${projectId}/ontology/draft`, {
        cache: "no-store",
      });
      if (!response.ok) return;
      const draft = (await response.json()) as { revision: number };
      setRevision(draft.revision);
    })();
  }, [projectId]);

  async function submit() {
    if (revision === null) return;
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await apiPost(
      `v1/projects/${projectId}/ontology/publish-proposals`,
      { note: note.trim() || undefined },
      `"${revision}"`,
    );
    setBusy(false);
    if (!result.ok) {
      setError(`提交失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNote("");
    setMessage("已提交待客户发布的提案。");
    router.push(`/w/${tenant}/p/${project}/ontology/proposals`);
    router.refresh();
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <input
        value={note}
        onChange={(event) => setNote(event.target.value)}
        placeholder="提交说明（可选）"
        className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs text-ink placeholder:text-ink/30"
      />
      <button
        type="button"
        onClick={() => void submit()}
        disabled={busy || revision === null}
        className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-800 disabled:opacity-40"
      >
        {busy ? "提交中…" : "提交待客户发布"}
      </button>
      {message ? <span className="text-xs text-emerald-700">{message}</span> : null}
      {error ? <span className="text-xs text-rose-700">{error}</span> : null}
    </div>
  );
}
