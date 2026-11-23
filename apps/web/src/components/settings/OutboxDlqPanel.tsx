"use client";

import { useCallback, useEffect, useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { OutboxEvent, OutboxEventListResponse } from "@/lib/api";
import type { SettingsProject } from "@/lib/settings";

const STATUS_TONE: Record<string, string> = {
  succeeded: "bg-emerald-100 text-emerald-700",
  pending: "bg-amber-100 text-amber-800",
  failed: "bg-rose-100 text-rose-700",
  dead: "bg-rose-200 text-rose-900",
};

/** Tenant-wide outbox view: filter events and replay dead-lettered ones. */
export function OutboxDlqPanel({
  tenantId,
  projects,
}: {
  tenantId: string;
  projects: SettingsProject[];
}) {
  const [projectId, setProjectId] = useState("");
  const [status, setStatus] = useState("");
  const [dlq, setDlq] = useState(false);
  const [topic, setTopic] = useState("");
  const [page, setPage] = useState<OutboxEventListResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const projectName = useCallback(
    (id: string) => projects.find((project) => project.id === id)?.name ?? id,
    [projects],
  );

  const load = useCallback(async () => {
    setError(null);
    const params = new URLSearchParams({ limit: "50", offset: "0" });
    if (projectId) params.set("projectId", projectId);
    if (dlq) params.set("dlq", "true");
    else if (status) params.set("status", status);
    if (topic.trim()) params.set("topic", topic.trim());
    const response = await fetch(
      `/api/backend/v1/tenants/${tenantId}/outbox-events?${params.toString()}`,
      { cache: "no-store" },
    );
    if (!response.ok) {
      setError(`加载 outbox 失败（HTTP ${response.status}）`);
      return;
    }
    setPage((await response.json()) as OutboxEventListResponse);
  }, [tenantId, projectId, status, dlq, topic]);

  useEffect(() => {
    void load();
  }, [load]);

  async function replay(event: OutboxEvent) {
    setBusy(event.id);
    setError(null);
    const result = await apiPost(
      `v1/projects/${event.projectId}/outbox-events/${event.id}/replay`,
      {},
    );
    setBusy(null);
    if (!result.ok) {
      setError(`重放失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    await load();
  }

  return (
    <section className="mt-6 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Outbox 与死信事件</h2>
          <p className="mt-1 text-xs leading-5 text-ink/50">
            全部项目的外发事件、重试次数与投递结果；死信事件可在此重放，重放会写审计并回到待投递。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
          >
            <option value="">全部项目</option>
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
          <select
            value={dlq ? "dlq" : status}
            onChange={(event) => {
              if (event.target.value === "dlq") {
                setDlq(true);
                setStatus("");
              } else {
                setDlq(false);
                setStatus(event.target.value);
              }
            }}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
          >
            <option value="">全部状态</option>
            <option value="pending">待投递</option>
            <option value="succeeded">已成功</option>
            <option value="failed">失败</option>
            <option value="dead">死信</option>
            <option value="dlq">DLQ（失败 + 死信）</option>
          </select>
          <input
            value={topic}
            onChange={(event) => setTopic(event.target.value)}
            placeholder="主题精确匹配"
            className="w-40 rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs font-semibold hover:bg-ink/5"
          >
            刷新
          </button>
        </div>
      </div>

      {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}
      {page ? <p className="mt-4 text-xs text-ink/45">共 {page.total} 条事件</p> : null}

      {page && page.items.length === 0 ? (
        <p className="mt-4 text-sm text-ink/50">当前筛选下没有 outbox 事件。</p>
      ) : page ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[1000px] text-left text-xs">
            <thead className="border-b border-ink/10 text-ink/45">
              <tr>
                <th className="py-2 pr-3">时间</th>
                <th className="py-2 pr-3">项目</th>
                <th className="py-2 pr-3">主题</th>
                <th className="py-2 pr-3">状态</th>
                <th className="py-2 pr-3">尝试</th>
                <th className="py-2 pr-3">错误 / 响应</th>
                <th className="py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((event) => (
                <tr key={event.id} className="border-b border-ink/5 align-top">
                  <td className="py-2 pr-3 font-mono text-[11px]">
                    {new Date(event.createdAt).toISOString().replace("T", " ").slice(0, 16)}
                  </td>
                  <td className="py-2 pr-3">{projectName(event.projectId)}</td>
                  <td className="py-2 pr-3 font-mono text-[11px]">{event.topic}</td>
                  <td className="py-2 pr-3">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] ${
                        STATUS_TONE[event.status] ?? "bg-ink/5 text-ink/60"
                      }`}
                    >
                      {event.status}
                    </span>
                  </td>
                  <td className="py-2 pr-3">{event.attempts}</td>
                  <td className="max-w-[280px] py-2 pr-3 text-ink/55">
                    <span className="block truncate" title={event.lastError ?? ""}>
                      {event.lastError ?? "—"}
                    </span>
                    {event.deliveryResponse ? (
                      <span className="text-[10px] text-ink/40">有外部确认响应</span>
                    ) : null}
                  </td>
                  <td className="py-2">
                    {event.status === "dead" || event.status === "failed" ? (
                      <button
                        type="button"
                        onClick={() => void replay(event)}
                        disabled={busy === event.id}
                        className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800 disabled:opacity-40"
                      >
                        {busy === event.id ? "重放中…" : "重放"}
                      </button>
                    ) : (
                      <details className="text-[11px] text-ink/50">
                        <summary className="cursor-pointer">载荷</summary>
                        <pre className="mt-1 max-h-32 overflow-auto rounded bg-ink/5 p-2 font-mono text-[10px]">
                          {JSON.stringify(event.payload, null, 2)}
                        </pre>
                      </details>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
