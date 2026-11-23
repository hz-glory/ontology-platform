"use client";

import { useCallback, useEffect, useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { SyncFailureListResponse } from "@/lib/api";
import type { SettingsProject } from "@/lib/settings";

/** Tenant-wide failed sync runs with mapping/connection context and retry. */
export function SyncFailurePanel({
  tenantId,
  tenantSlug,
  projects,
}: {
  tenantId: string;
  tenantSlug: string;
  projects: SettingsProject[];
}) {
  const [projectId, setProjectId] = useState("");
  const [page, setPage] = useState<SyncFailureListResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const projectSlug = useCallback(
    (id: string) => projects.find((project) => project.id === id)?.slug,
    [projects],
  );

  const load = useCallback(async () => {
    setError(null);
    const params = new URLSearchParams({ limit: "50", offset: "0" });
    if (projectId) params.set("projectId", projectId);
    const response = await fetch(
      `/api/backend/v1/tenants/${tenantId}/sync-failures?${params.toString()}`,
      { cache: "no-store" },
    );
    if (!response.ok) {
      setError(`加载同步失败记录失败（HTTP ${response.status}）`);
      return;
    }
    setPage((await response.json()) as SyncFailureListResponse);
  }, [tenantId, projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function retry(runId: string) {
    setBusy(runId);
    setError(null);
    const result = await apiPost(
      `v1/tenants/${tenantId}/sync-failures/${runId}/retry`,
      {},
    );
    setBusy(null);
    if (!result.ok) {
      setError(`重试失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    await load();
  }

  return (
    <section className="mt-6 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">同步失败记录</h2>
          <p className="mt-1 text-xs leading-5 text-ink/50">
            汇总全部项目的失败同步运行，按映射与连接展示错误与行级错误数；重试会新建一次关联到原 run 的同步。
          </p>
        </div>
        <div className="flex items-center gap-2">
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
      {page ? <p className="mt-4 text-xs text-ink/45">共 {page.total} 条失败记录</p> : null}

      {page && page.items.length === 0 ? (
        <p className="mt-4 text-sm text-ink/50">当前没有失败的同步运行。</p>
      ) : page ? (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full min-w-[880px] text-left text-xs">
            <thead className="border-b border-ink/10 text-ink/45">
              <tr>
                <th className="py-2 pr-3">时间</th>
                <th className="py-2 pr-3">项目</th>
                <th className="py-2 pr-3">映射 / 对象类型</th>
                <th className="py-2 pr-3">连接</th>
                <th className="py-2 pr-3">错误</th>
                <th className="py-2 pr-3">尝试</th>
                <th className="py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {page.items.map((run) => {
                const slug = projectSlug(run.projectId);
                return (
                  <tr key={run.id} className="border-b border-ink/5 align-top">
                    <td className="py-2 pr-3 font-mono text-[11px]">
                      {new Date(run.startedAt).toISOString().replace("T", " ").slice(0, 16)}
                    </td>
                    <td className="py-2 pr-3">{run.projectName}</td>
                    <td className="py-2 pr-3">
                      <span className="font-semibold">{run.mappingName}</span>
                      <span className="ml-1 font-mono text-[10px] text-ink/45">
                        {run.objectType}
                      </span>
                    </td>
                    <td className="py-2 pr-3">{run.connectionName}</td>
                    <td className="max-w-[220px] py-2 pr-3 text-ink/60">
                      <span className="block truncate" title={run.error ?? ""}>
                        {run.error ?? "—"}
                      </span>
                      {run.errorCount > 0 ? (
                        <span className="text-[10px] text-rose-600">
                          {run.errorCount} 条行级错误
                        </span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3">
                      #{run.attempt}
                      {run.retryOf ? (
                        <span className="block text-[10px] text-ink/40">重试自上一失败</span>
                      ) : null}
                    </td>
                    <td className="py-2">
                      <div className="flex flex-wrap items-center gap-2">
                        {slug ? (
                          <a
                            href={`/w/${tenantSlug}/p/${slug}/ontology/integrations/runs/${run.id}`}
                            className="text-[11px] font-semibold text-accent hover:underline"
                          >
                            详情
                          </a>
                        ) : null}
                        <button
                          type="button"
                          onClick={() => void retry(run.id)}
                          disabled={busy === run.id}
                          className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800 disabled:opacity-40"
                        >
                          {busy === run.id ? "重试中…" : "重试"}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
