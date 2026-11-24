import Link from "next/link";

import { Badge, PageHeader, Panel, type Tone } from "@/components/ontology/ui";
import { ExportsManager } from "@/components/settings/ExportsManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { listTenantExports } from "@/lib/api";
import { backendDownloadHref } from "@/lib/downloads";
import { formatDateTime } from "@/lib/format";
import { getProjects, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "数据导出 · ODP Core" };

const STATUS_TONE: Record<string, Tone> = {
  queued: "warning",
  running: "accent",
  completed: "success",
  failed: "danger",
};

export default async function ExportsPage({
  params,
}: {
  params: Promise<{ tenant: string }>;
}) {
  const { tenant: slug } = await params;
  const tenant = await getSettingsTenant(slug);
  const [projects, jobs] = await Promise.all([
    getProjects(tenant.id),
    listTenantExports(tenant.id),
  ]);

  return (
    <SettingsShell tenantSlug={slug} active="exports">
      <PageHeader
        eyebrow="Settings · data governance"
        title="数据导出"
        description="按项目或租户生成完整快照：本体 schema、对象 JSONL、审计 CSV 与清单，打包为 ZIP 供下载。"
      />

      <Panel>
        <h2 className="text-base font-semibold">新建导出</h2>
        <p className="mt-1 text-sm text-ink/55">
          导出包含审计数据，仅 owner/admin 可创建；后台 worker 生成后状态变为「completed」。
        </p>
        <div className="mt-4">
          <ExportsManager tenantId={tenant.id} projects={projects} />
        </div>
      </Panel>

      <Panel>
        <h2 className="text-base font-semibold">导出记录</h2>
        {jobs.length === 0 ? (
          <p className="mt-3 text-sm text-ink/50">还没有导出任务。</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="pb-3 pr-4 font-medium">范围</th>
                  <th className="pb-3 pr-4 font-medium">状态</th>
                  <th className="pb-3 pr-4 font-medium">统计</th>
                  <th className="pb-3 pr-4 font-medium">创建时间</th>
                  <th className="pb-3 font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {jobs.map((job) => (
                  <tr key={job.id} className="align-top">
                    <td className="py-3 pr-4">
                      <span className="font-medium">
                        {job.scope === "project" ? "项目" : "租户"}
                      </span>
                      {job.projectId ? (
                        <p className="mt-0.5 font-mono text-[11px] text-ink/40">
                          {projects.find((project) => project.id === job.projectId)?.name ??
                            job.projectId}
                        </p>
                      ) : null}
                    </td>
                    <td className="py-3 pr-4">
                      <Badge tone={STATUS_TONE[job.status] ?? "neutral"}>{job.status}</Badge>
                      {job.error ? (
                        <p className="mt-1 max-w-xs text-[11px] text-rose-600">{job.error}</p>
                      ) : null}
                    </td>
                    <td className="py-3 pr-4 text-xs text-ink/60">
                      {job.status === "completed"
                        ? `${Number(job.stats.objects ?? 0)} 对象 / ${Number(job.stats.auditEvents ?? 0)} 审计 / ${Number(job.stats.schemas ?? 0)} schema`
                        : "—"}
                    </td>
                    <td className="py-3 pr-4 text-xs text-ink/50">
                      {formatDateTime(job.createdAt, "UTC")}
                    </td>
                    <td className="py-3">
                      {job.status === "completed" ? (
                        <Link
                          href={backendDownloadHref(
                            `/v1/tenants/${tenant.id}/exports/${job.id}/download`,
                          )}
                          className="text-xs font-semibold text-accent hover:underline"
                        >
                          下载 ZIP
                        </Link>
                      ) : (
                        <span className="text-xs text-ink/30">等待生成</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <p className="text-xs text-ink/45">
        审计与对象导出会绕过字段脱敏，请按内部数据合规要求保管下载文件。
      </p>
    </SettingsShell>
  );
}
