"use client";

import { useCallback, useEffect, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";

type Thread = {
  id: string;
  title: string;
  status: string;
  createdBy: string | null;
  createdAt: string;
  updatedAt: string;
  archivedAt: string | null;
};

type Run = {
  id: string;
  status: string;
  provider: string;
  model: string;
  steps: number;
  createdAt: string;
};

export function AgentSessions({ projectId }: { projectId: string }) {
  const base = `/api/backend/v1/projects/${encodeURIComponent(projectId)}/agent/threads`;
  const [threads, setThreads] = useState<Thread[]>([]);
  const [runs, setRuns] = useState<Record<string, Run[]>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await fetch(`${base}?includeArchived=true`, { cache: "no-store" });
      if (!response.ok) throw new Error(`会话列表失败（HTTP ${response.status}）`);
      const payload = (await response.json()) as { items: Thread[] };
      setThreads(payload.items ?? []);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "会话列表失败");
    }
  }, [base]);

  useEffect(() => {
    void load();
  }, [load]);

  async function update(id: string, action: "rename" | "archive", title?: string) {
    setBusy(true);
    setError(null);
    try {
      const url = action === "archive" ? `${base}/${id}/archive` : `${base}/${id}`;
      const response = await fetch(url, {
        method: action === "archive" ? "POST" : "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(action === "archive" ? { archive: true } : { title }),
      });
      if (!response.ok) {
        const payload = (await response.json().catch(() => null)) as {
          error?: { message?: string };
        } | null;
        throw new Error(payload?.error?.message ?? `操作失败（HTTP ${response.status}）`);
      }
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function loadRuns(id: string) {
    const response = await fetch(`${base}/${id}/runs`, { cache: "no-store" });
    if (!response.ok) return;
    const payload = (await response.json()) as { items: Run[] };
    setRuns((current) => ({ ...current, [id]: payload.items ?? [] }));
  }

  return (
    <Panel>
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold">会话管理</h3>
          <p className="mt-1 text-xs text-ink/45">重命名或归档历史会话，查看每次运行的模型、步数与结果。</p>
        </div>
        <Badge>{threads.length} 个会话</Badge>
      </div>
      {error ? <p className="mt-3 text-xs text-rose-600">{error}</p> : null}
      <div className="mt-4 space-y-2">
        {threads.length === 0 ? (
          <p className="text-xs text-ink/45">还没有会话。</p>
        ) : (
          threads.map((thread) => (
            <div key={thread.id} className="rounded-xl border border-ink/10 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold">{thread.title}</span>
                <Badge tone={thread.status === "active" ? "success" : "neutral"}>
                  {thread.status}
                </Badge>
                <span className="ml-auto font-mono text-[10px] text-ink/35">{thread.id}</span>
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <input
                  defaultValue={thread.title}
                  onBlur={(event) => {
                    const next = event.target.value.trim();
                    if (next && next !== thread.title) void update(thread.id, "rename", next);
                  }}
                  aria-label="会话标题"
                  className="rounded-lg border border-ink/15 px-2 py-1 text-xs"
                />
                <button
                  type="button"
                  disabled={busy || thread.status !== "active"}
                  onClick={() => {
                    if (window.confirm("确认归档该会话？")) void update(thread.id, "archive");
                  }}
                  className="rounded-lg border border-ink/15 px-2 py-1 text-[11px] text-ink/60 disabled:opacity-40"
                >
                  归档
                </button>
                <button
                  type="button"
                  onClick={() => void loadRuns(thread.id)}
                  className="rounded-lg border border-ink/15 px-2 py-1 text-[11px] text-ink/60"
                >
                  运行历史
                </button>
              </div>
              {runs[thread.id] ? (
                <ul className="mt-2 space-y-1">
                  {runs[thread.id].length === 0 ? (
                    <li className="text-[11px] text-ink/40">没有运行记录。</li>
                  ) : (
                    runs[thread.id].map((run) => (
                      <li key={run.id} className="font-mono text-[10px] text-ink/50">
                        {run.status} · {run.provider}/{run.model} · {run.steps} 步 · {run.createdAt}
                      </li>
                    ))
                  )}
                </ul>
              ) : null}
            </div>
          ))
        )}
      </div>
    </Panel>
  );
}
