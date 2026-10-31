import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { fetchActionExecution, isApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ExecutionDetailPageProps = {
  params: Promise<{ tenant: string; project: string; executionId: string }>;
};

export default async function ExecutionDetailPage({
  params,
}: ExecutionDetailPageProps) {
  const { tenant, project, executionId } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let execution;
  try {
    execution = await fetchActionExecution(context.project.id, executionId);
  } catch (error) {
    if (isApiError(error, "ACTION_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  const target = execution.target;
  const targetHref = target
    ? `${basePath}/data/${encodeURIComponent(target.objectType)}/${encodeURIComponent(
        target.primaryKey,
      )}`
    : null;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Action execution"
        title={execution.actionType}
        description={`版本 v${execution.actionVersion} · 申请人 ${execution.requestedBy}`}
        actions={
          <>
            <StatusBadge status={execution.status} />
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回执行日志
            </Link>
            {targetHref ? (
              <Link
                href={targetHref}
                className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
              >
                查看目标对象
              </Link>
            ) : null}
          </>
        }
      />

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetaCard label="执行 ID" value={execution.id} mono />
        <MetaCard label="创建时间" value={formatDateTime(execution.createdAt)} />
        <MetaCard label="更新时间" value={formatDateTime(execution.updatedAt)} />
        <MetaCard label="审计事件" value={`${execution.auditEventIds.length} 条`} />
      </section>

      <div className="grid gap-6 xl:grid-cols-[1.2fr_0.8fr]">
        <div className="space-y-6">
          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold">提交参数</h3>
              <Badge tone="accent">{execution.actionType}</Badge>
            </div>
            <JsonBlock value={execution.parameters} />
          </Panel>

          {execution.error ? (
            <Panel className="border-rose-200 bg-rose-50/70">
              <h3 className="text-base font-semibold text-rose-900">执行失败</h3>
              <p className="mt-2 font-mono text-sm text-rose-800">
                {String(execution.error.code ?? "ERROR")}
              </p>
              <p className="mt-1 text-sm text-rose-800">
                {String(execution.error.message ?? "")}
              </p>
              {Array.isArray(execution.error.details) &&
              execution.error.details.length > 0 ? (
                <JsonBlock value={execution.error.details} />
              ) : null}
            </Panel>
          ) : null}

          <Panel>
            <h3 className="text-base font-semibold">执行结果</h3>
            {execution.result ? (
              <JsonBlock value={execution.result} />
            ) : (
              <p className="mt-3 text-sm text-ink/50">
                {execution.status === "pending_approval"
                  ? "等待审批通过后才会执行规则并生成结果。"
                  : "暂无执行结果。"}
              </p>
            )}
          </Panel>
        </div>

        <div className="space-y-6">
          <Panel>
            <h3 className="text-base font-semibold">目标对象</h3>
            {target ? (
              <dl className="mt-4 space-y-3 text-sm">
                <div>
                  <dt className="text-xs font-semibold text-ink/45">标题</dt>
                  <dd className="mt-0.5">{target.title}</dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold text-ink/45">类型 / 主键</dt>
                  <dd className="mt-0.5 font-mono text-xs text-ink/60">
                    {target.objectType} · {target.primaryKey}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs font-semibold text-ink/45">revision</dt>
                  <dd className="mt-0.5 text-xs text-ink/60">{target.revision}</dd>
                </div>
              </dl>
            ) : (
              <p className="mt-3 text-sm text-ink/50">该动作没有唯一目标对象。</p>
            )}
          </Panel>

          <Panel>
            <h3 className="text-base font-semibold">审批</h3>
            {execution.approval ? (
              <div className="mt-4 space-y-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={execution.approval.status} />
                  <Badge>
                    {execution.approval.approvalCount}/{execution.approval.quorum}
                  </Badge>
                </div>
                <p className="text-xs leading-5 text-ink/55">
                  申请人 {execution.approval.requestedBy}
                </p>
                {execution.approval.requiredRoles.length > 0 ? (
                  <p className="text-xs leading-5 text-ink/55">
                    角色：{execution.approval.requiredRoles.join("、")}
                  </p>
                ) : null}
                {execution.approval.requiredGroups.length > 0 ? (
                  <p className="text-xs leading-5 text-ink/55">
                    组：{execution.approval.requiredGroups.join("、")}
                  </p>
                ) : null}
                {execution.approval.timeout ? (
                  <p className="text-xs leading-5 text-ink/45">
                    timeout {execution.approval.timeout}
                  </p>
                ) : null}
                {execution.approval.decidedAt ? (
                  <p className="text-xs leading-5 text-ink/45">
                    决策时间 {formatDateTime(execution.approval.decidedAt)}
                  </p>
                ) : null}
                <p className="text-xs leading-5 text-ink/45">
                  审批操作在 E5 提供 Web 入口；当前可通过审批 API 处理。
                </p>
              </div>
            ) : (
              <p className="mt-3 text-sm text-ink/50">该执行不需要审批。</p>
            )}
          </Panel>

          <Panel>
            <h3 className="text-base font-semibold">审计事件</h3>
            {execution.auditEventIds.length === 0 ? (
              <p className="mt-3 text-sm text-ink/50">暂无关联审计事件。</p>
            ) : (
              <ul className="mt-3 space-y-1.5">
                {execution.auditEventIds.map((id) => (
                  <li key={id} className="font-mono text-[11px] text-ink/50">
                    {id}
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}

function MetaCard({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
        {label}
      </p>
      <p
        className={`mt-2 break-all text-sm text-ink/80 ${mono ? "font-mono text-xs" : ""}`}
      >
        {value}
      </p>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="mt-3 max-h-96 overflow-auto rounded-xl bg-ink/[0.04] p-4 font-mono text-[11px] leading-5 text-ink/70">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}
