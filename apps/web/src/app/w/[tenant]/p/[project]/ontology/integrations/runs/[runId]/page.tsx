import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { fetchSyncErrors, fetchSyncRun, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type SyncRunPageProps = {
  params: Promise<{ tenant: string; project: string; runId: string }>;
};

export default async function SyncRunPage({ params }: SyncRunPageProps) {
  const { tenant, project, runId } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let run;
  let errors;
  try {
    [run, errors] = await Promise.all([
      fetchSyncRun(context.project.id, runId),
      fetchSyncErrors(context.project.id, runId, { limit: 200 }),
    ]);
  } catch (error) {
    if (isApiError(error, "SYNC_RUN_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Sync run"
        title={`${run.mode} 同步`}
        description={`开始于 ${formatDateTime(run.startedAt, timezone)} · 映射 ${run.mappingId}`}
        actions={
          <>
            <StatusBadge status={run.status} />
            <Link
              href={`${basePath}/integrations`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回数据集成
            </Link>
          </>
        }
      />

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="读取" value={run.stats.read} />
        <Stat label="新建" value={run.stats.created} />
        <Stat label="更新" value={run.stats.updated} />
        <Stat label="跳过" value={run.stats.skipped} />
        <Stat label="删除" value={run.stats.deleted} />
        <Stat label="错误" value={run.stats.errors} danger={run.stats.errors > 0} />
        <Stat label="关系新建" value={run.stats.linksCreated} />
        <Stat label="关系删除" value={run.stats.linksDeleted} />
      </section>

      <div className="grid gap-6 xl:grid-cols-[1.1fr_0.9fr]">
        <Panel>
          <h3 className="text-base font-semibold">运行信息</h3>
          <dl className="mt-4 space-y-3 text-sm">
            <Row label="运行 ID" value={run.id} mono />
            <Row label="模式" value={run.mode} />
            <Row label="触发" value={formatTrigger(run.trigger, run.attempt)} />
            <Row label="状态" value={run.status} />
            <Row label="开始" value={formatDateTime(run.startedAt, timezone)} />
            <Row label="结束" value={formatDateTime(run.finishedAt, timezone)} />
            <Row label="Watermark 前" value={run.watermarkBefore ?? "—"} mono />
            <Row label="Watermark 后" value={run.watermarkAfter ?? "—"} mono />
          </dl>
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">结果说明</h3>
          {run.error ? (
            <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {run.error}
            </p>
          ) : null}
          {run.stats.errors > 0 ? (
            <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm leading-6 text-amber-800">
              本运行有 {run.stats.errors} 个行级错误，状态为 partial。
              mapping watermark 未推进，修复源数据或映射后重试会重新读取这些行。
            </p>
          ) : (
            <p className="mt-3 text-sm leading-6 text-ink/55">
              所有读取行均已处理。内容未变化的行会跳过且不提升对象 revision。
            </p>
          )}
          <p className="mt-4 text-xs leading-5 text-ink/40">
            同步成功时会写入审计事件与 outbox；对象可在“数据”页浏览。
          </p>
        </Panel>
      </div>

      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold">行级错误</h3>
          <Badge tone={errors.items.length > 0 ? "danger" : "success"}>
            {errors.items.length} 条
          </Badge>
        </div>
        {errors.items.length === 0 ? (
          <p className="mt-3 text-sm text-emerald-700">没有行级错误。</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[56rem] text-left text-xs">
              <thead className="text-ink/40">
                <tr>
                  <th className="py-2 pr-3 font-medium">行</th>
                  <th className="py-2 pr-3 font-medium">主键</th>
                  <th className="py-2 pr-3 font-medium">列 / 属性</th>
                  <th className="py-2 pr-3 font-medium">代码</th>
                  <th className="py-2 pr-3 font-medium">说明</th>
                  <th className="py-2 pr-3 font-medium">原始值</th>
                </tr>
              </thead>
              <tbody>
                {errors.items.map((error) => (
                  <tr key={error.id} className="border-t border-ink/5 align-top">
                    <td className="py-2 pr-3">{error.rowNumber}</td>
                    <td className="py-2 pr-3 font-mono">{error.primaryKey ?? "—"}</td>
                    <td className="py-2 pr-3 font-mono text-[11px]">
                      {error.column ?? "—"}
                      {error.property ? ` / ${error.property}` : ""}
                    </td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-rose-700">
                      {error.code}
                    </td>
                    <td className="py-2 pr-3">{error.message}</td>
                    <td className="py-2 pr-3 max-w-56 break-all font-mono text-[10px] text-ink/50">
                      {error.rawValue ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}

function Stat({
  label,
  value,
  danger = false,
}: {
  label: string;
  value: number;
  danger?: boolean;
}) {
  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
        {label}
      </p>
      <p
        className={`mt-2 text-2xl font-semibold tracking-tight ${
          danger ? "text-rose-700" : "text-ink"
        }`}
      >
        {value}
      </p>
    </div>
  );
}

function Row({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex flex-col gap-0.5 sm:flex-row sm:gap-3">
      <dt className="w-32 shrink-0 text-xs font-semibold text-ink/40">{label}</dt>
      <dd className={`break-all text-ink/75 ${mono ? "font-mono text-xs" : ""}`}>
        {value}
      </dd>
    </div>
  );
}

function formatTrigger(trigger: string, attempt: number): string {
  if (trigger === "scheduled") {
    return "定时调度";
  }
  if (trigger === "retry") {
    return `失败重试 · 第 ${attempt} 次`;
  }
  return "手动";
}