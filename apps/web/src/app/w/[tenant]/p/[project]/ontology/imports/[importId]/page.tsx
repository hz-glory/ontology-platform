import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import {
  Badge,
  MetricCard,
  PageHeader,
  Panel,
  StatusBadge,
} from "@/components/ontology/ui";
import {
  ImportAutoRefresh,
  ImportCancelButton,
} from "@/components/ontology/imports/ImportJobControls";
import { isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import {
  IMPORT_TERMINAL_STATUSES,
  importErrorsHref,
  importProgress,
  numberStat,
  type ImportJob,
} from "@/lib/imports";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import { settingsGet } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "导入任务 · ODP Core" };

type ImportDetailPageProps = {
  params: Promise<{ tenant: string; project: string; importId: string }>;
};

export default async function ImportDetailPage({ params }: ImportDetailPageProps) {
  const { tenant, project, importId } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let job: ImportJob;
  try {
    job = await settingsGet<ImportJob>(
      `/api/v1/projects/${encodeURIComponent(context.project.id)}/imports/${encodeURIComponent(
        importId,
      )}`,
    );
  } catch (error) {
    if (isApiError(error) && error.status === 404) {
      notFound();
    }
    throw error;
  }

  const progress = importProgress(job);
  const terminal = IMPORT_TERMINAL_STATUSES.has(job.status);
  const linkErrors = numberStat(job.stats, "linkErrors");
  const linksCreated = numberStat(job.stats, "linksCreated");

  return (
    <div className="space-y-6">
      <ImportAutoRefresh active={!terminal} />

      <PageHeader
        eyebrow="Data import"
        title={job.filename}
        description={`${job.objectType} · ${job.mode} · ${job.rowCount} 行 · 任务 ${job.id.slice(
          0,
          8,
        )}`}
        actions={
          <>
            <StatusBadge status={job.status} />
            <Link
              href={`${basePath}/imports`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回列表
            </Link>
            <a
              href={importErrorsHref(context.project.id, job.id)}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              下载错误 CSV
            </a>
            {!terminal ? (
              <ImportCancelButton
                projectId={context.project.id}
                importId={job.id}
                disabled={Boolean(job.cancelRequestedAt)}
              />
            ) : null}
          </>
        }
      />

      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p className="text-sm font-semibold">处理进度</p>
            <p className="mt-1 text-xs text-ink/50">
              {progress.processed} / {progress.total} 行 ·{" "}
              {job.status === "queued" ? "等待 worker 领取" : `${progress.percent}%`}
            </p>
          </div>
          {job.cancelRequestedAt ? <Badge tone="warning">已请求取消</Badge> : null}
        </div>
        <div className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-ink/5">
          <div
            className={`h-full rounded-full transition-all ${
              job.status === "failed" ? "bg-rose-500" : "bg-accent"
            }`}
            style={{ width: `${progress.percent}%` }}
          />
        </div>
        {job.error ? (
          <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-2 font-mono text-xs text-rose-700">
            {job.error}
          </p>
        ) : null}
      </Panel>

      <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard label="总行数" value={progress.total} detail={`文件 ${job.fileSize} 字节`} />
        <MetricCard label="新建" value={progress.created} tone="success" />
        <MetricCard label="更新" value={progress.updated} tone="accent" />
        <MetricCard
          label="失败"
          value={progress.failed}
          tone={progress.failed > 0 ? "danger" : "neutral"}
          detail={job.errorCount > 0 ? `共 ${job.errorCount} 条错误记录` : "无逐行错误"}
        />
      </section>

      <section className="grid gap-4 lg:grid-cols-[1.3fr_0.7fr]">
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">逐行错误</h2>
            <span className="text-xs text-ink/45">
              {job.errors.length < job.errorCount
                ? `显示前 ${job.errors.length} 条 / 共 ${job.errorCount} 条`
                : `${job.errorCount} 条`}
            </span>
          </div>
          {job.errors.length === 0 ? (
            <p className="mt-4 text-sm text-ink/55">
              没有逐行错误。若任务仍在执行，错误会在完成后出现。
            </p>
          ) : (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[40rem] text-xs">
                <thead>
                  <tr className="border-b border-ink/10 text-left uppercase tracking-[0.12em] text-ink/40">
                    <th className="pb-2 pr-3 font-medium">行</th>
                    <th className="pb-2 pr-3 font-medium">列 / 属性</th>
                    <th className="pb-2 pr-3 font-medium">代码</th>
                    <th className="pb-2 pr-3 font-medium">信息</th>
                    <th className="pb-2 font-medium">原始值</th>
                  </tr>
                </thead>
                <tbody>
                  {job.errors.map((error) => (
                    <tr key={error.id} className="border-b border-ink/5 last:border-0">
                      <td className="py-2 pr-3 font-mono text-ink/50">
                        {error.lineNumber ?? error.rowNumber}
                      </td>
                      <td className="py-2 pr-3 font-mono text-ink/60">
                        {error.column ?? error.property ?? "—"}
                      </td>
                      <td className="py-2 pr-3 font-mono text-rose-700">{error.code}</td>
                      <td className="py-2 pr-3 text-ink/70">{error.message}</td>
                      <td className="max-w-[14rem] truncate py-2 font-mono text-ink/45">
                        {error.rawValue ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel>
          <h2 className="text-lg font-semibold">任务信息</h2>
          <dl className="mt-4 space-y-2 text-sm">
            <Row label="对象类型" value={<span className="font-mono">{job.objectType}</span>} />
            <Row label="写入模式" value={job.mode} />
            <Row label="发起人" value={job.requestedBy ?? "—"} />
            <Row label="创建时间" value={formatDateTime(job.createdAt, timezone)} />
            <Row label="开始时间" value={formatDateTime(job.startedAt, timezone)} />
            <Row label="结束时间" value={formatDateTime(job.finishedAt, timezone)} />
            <Row label="文件保留至" value={formatDateTime(job.expiresAt, timezone)} />
            <Row label="关系链接" value={`${linksCreated} 创建 · ${linkErrors} 错误`} />
          </dl>

          <p className="mt-5 text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
            字段映射
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {Object.entries(job.mapping).map(([column, property]) => (
              <span
                key={column}
                className="rounded-full border border-ink/10 bg-ink/[0.03] px-2.5 py-1 font-mono text-[0.7rem] text-ink/60"
              >
                {column} → {property}
              </span>
            ))}
          </div>
        </Panel>
      </section>
    </div>
  );
}

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <dt className="text-ink/50">{label}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  );
}