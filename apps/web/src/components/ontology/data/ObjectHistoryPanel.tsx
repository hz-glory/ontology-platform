"use client";

import { useCallback, useEffect, useState } from "react";

import { formatDateTime } from "@/lib/format";

type Snapshot = {
  revision: number;
  eventType: string;
  actorType: string;
  createdAt: string;
  data: Record<string, unknown>;
};

type SnapshotDetail = {
  snapshot: Snapshot;
  currentRevision: number;
  changes: Array<{ path: string; changeType: string; before?: unknown; after?: unknown }>;
};

async function apiFetch<T>(path: string): Promise<T> {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { error?: { message?: string } } | null;
    throw new Error(payload?.error?.message ?? `请求失败 (${response.status})`);
  }
  return (await response.json()) as T;
}

type ObjectHistoryPanelProps = {
  projectId: string;
  objectType: string;
  primaryKey: string;
  timezone?: string;
};

export function ObjectHistoryPanel({
  projectId,
  objectType,
  primaryKey,
  timezone = "UTC",
}: ObjectHistoryPanelProps) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/objects/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}/history`;
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [detail, setDetail] = useState<SnapshotDetail | null>(null);
  const [failure, setFailure] = useState<string | null>(null);

  const reload = useCallback(async () => {
    try {
      const payload = await apiFetch<{ items: Snapshot[] }>(base);
      setSnapshots(payload.items);
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "无法加载历史");
    }
  }, [base]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function inspect(revision: number) {
    setFailure(null);
    try {
      setDetail(await apiFetch<SnapshotDetail>(`${base}/snapshot?revision=${revision}`));
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "快照加载失败");
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-ink/50">基于对象审计与 revision 只读回放，不产生写路径。</p>
        <a
          className="rounded-lg border border-ink/15 px-3 py-1 text-xs text-ink/70 hover:bg-paper"
          href={`${base}/export?format=csv`}
        >
          导出 CSV
        </a>
      </div>

      {failure ? <p className="text-xs text-red-700">{failure}</p> : null}

      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-2">
          {snapshots.length === 0 ? (
            <p className="text-sm text-ink/45">暂无历史快照。</p>
          ) : (
            snapshots.map((item) => (
              <button
                key={`${item.revision}-${item.createdAt}`}
                type="button"
                onClick={() => void inspect(item.revision)}
                className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left text-sm ${
                  detail?.snapshot.revision === item.revision
                    ? "border-ink bg-paper"
                    : "border-ink/10 hover:bg-paper/60"
                }`}
              >
                <span className="font-medium">revision {item.revision}</span>
                <span className="text-xs text-ink/45">
                  {formatDateTime(item.createdAt, timezone)} · {item.eventType.replace("object.", "")}
                </span>
              </button>
            ))
          )}
        </div>

        <div className="rounded-xl border border-ink/10 p-3">
          {detail === null ? (
            <p className="text-sm text-ink/45">选择左侧快照查看当时数据与当前态差异。</p>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-ink/55">
                revision {detail.snapshot.revision} → 当前 revision {detail.currentRevision}
              </p>
              {detail.changes.length === 0 ? (
                <p className="text-sm text-ink/45">与当前态一致。</p>
              ) : (
                <ul className="space-y-2">
                  {detail.changes.map((change) => (
                    <li key={change.path} className="rounded-lg bg-paper/70 px-2 py-1 text-xs">
                      <span className="font-medium text-ink/75">{change.path}</span> · {change.changeType}
                      <div className="mt-1 text-ink/55">
                        {String(change.before ?? "—")} → {String(change.after ?? "—")}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
              <details className="text-xs text-ink/55">
                <summary className="cursor-pointer">当时对象数据</summary>
                <pre className="mt-2 max-h-48 overflow-auto rounded-lg bg-paper p-2 text-[11px]">
                  {JSON.stringify(detail.snapshot.data, null, 2)}
                </pre>
              </details>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
