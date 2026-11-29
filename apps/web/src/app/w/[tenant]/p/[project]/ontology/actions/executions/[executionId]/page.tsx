import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { ApprovalDecisionButtons } from "@/components/ontology/actions/ApprovalDecisionButtons";
import { CompensateButton } from "@/components/ontology/actions/CompensateButton";
import { OutboxReplayButton } from "@/components/ontology/actions/OutboxReplayButton";
import { RevertButton } from "@/components/ontology/actions/RevertButton";
import {
  ApprovalSlaBadges,
  ApprovalStageList,
  approvalSlaInfo,
  approvalTimeoutInfo,
  timeoutText,
  VoteList,
} from "@/lib/approval-display";
import {
  fetchActionExecution,
  fetchExecutionOutboxEvents,
  isApiError,
} from "@/lib/api";
import type { OutboxEvent } from "@/lib/api";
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
  const timezone = context.tenant.timezone || "UTC";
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
  const timeoutInfo = approvalTimeoutInfo(
    execution.approval?.timeout,
    execution.approval?.stageStartedAt ?? execution.createdAt,
  );
  const slaInfo = approvalSlaInfo(
    execution.approval?.timeout,
    execution.approval?.stageStartedAt ?? execution.createdAt,
  );

  let outboxEvents: OutboxEvent[] = [];
  try {
    outboxEvents = (
      await fetchExecutionOutboxEvents(context.project.id, executionId)
    ).items;
  } catch (error) {
    if (!isApiError(error)) {
      throw error;
    }
  }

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
        <MetaCard label="创建时间" value={formatDateTime(execution.createdAt, timezone)} />
        <MetaCard label="更新时间" value={formatDateTime(execution.updatedAt, timezone)} />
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

          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-base font-semibold">外部写回 / outbox</h3>
              <Badge>{outboxEvents.length} 条</Badge>
            </div>
            {outboxEvents.length === 0 ? (
              <p className="mt-3 text-sm text-ink/50">
                该执行没有外部写回副作用，或执行尚未完成。
              </p>
            ) : (
              <ul className="mt-4 space-y-3">
                {outboxEvents.map((event) => (
                  <li
                    key={event.id}
                    className="rounded-xl border border-ink/10 bg-ink/[0.02] p-3"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <OutboxStatusBadge status={event.status} />
                          <span className="font-mono text-[11px] text-ink/50">
                            {event.topic}
                          </span>
                        </div>
                        <p className="mt-1 font-mono text-[10px] text-ink/35">
                          {event.id}
                        </p>
                      </div>
                      {event.status === "dead" || event.status === "failed" ? (
                        <OutboxReplayButton
                          tenant={context.tenant.slug}
                          project={context.project.slug}
                          executionId={executionId}
                          eventId={event.id}
                        />
                      ) : null}
                    </div>
                    <dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2">
                      <OutboxMeta label="尝试次数" value={String(event.attempts)} />
                      <OutboxMeta
                        label="可用时间"
                        value={formatDateTime(event.availableAt, timezone)}
                      />
                      <OutboxMeta
                        label="处理时间"
                        value={
                          event.processedAt ? formatDateTime(event.processedAt, timezone) : "—"
                        }
                      />
                      <OutboxMeta
                        label="耗时"
                        value={
                          event.deliveryDurationMs !== null
                            ? `${event.deliveryDurationMs} ms`
                            : "—"
                        }
                      />
                      <OutboxMeta
                        label="幂等键"
                        value={event.idempotencyKey ?? "—"}
                        mono
                      />
                    </dl>
                    {event.lastError ? (
                      <p className="mt-3 rounded-lg bg-rose-50 px-3 py-2 font-mono text-[11px] leading-5 text-rose-700">
                        {event.lastError}
                      </p>
                    ) : null}
                    <div className="mt-3 rounded-lg border border-ink/10 bg-white/70 px-3 py-2">
                      <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink/35">
                        外部确认
                      </p>
                      {event.deliveryResponse ? (
                        <>
                          <p className="mt-1 text-xs text-ink/70">
                            {describeDeliveryResponse(event.deliveryResponse)}
                          </p>
                          <details className="mt-2">
                            <summary className="cursor-pointer text-xs font-semibold text-ink/55">
                              确认明细
                            </summary>
                            <JsonBlock value={event.deliveryResponse} />
                          </details>
                        </>
                      ) : (
                        <p className="mt-1 text-xs text-ink/45">
                          暂无投递响应。
                        </p>
                      )}
                    </div>
                    <details className="mt-3">
                      <summary className="cursor-pointer text-xs font-semibold text-ink/55">
                        投递载荷
                      </summary>
                      <JsonBlock value={event.payload} />
                    </details>
                  </li>
                ))}
              </ul>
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
            <h3 className="text-base font-semibold">补偿</h3>
            {execution.compensatesExecutionId ||
            execution.compensatedByExecutionId ||
            execution.compensationReason ? (
              <div className="mt-4 space-y-3 text-sm">
                {execution.compensatesExecutionId ? (
                  <div>
                    <p className="text-xs font-semibold text-ink/45">本执行补偿原执行</p>
                    <Link
                      href={`${basePath}/actions/executions/${execution.compensatesExecutionId}`}
                      className="mt-0.5 block font-mono text-[11px] text-accent underline-offset-2 hover:underline"
                    >
                      {execution.compensatesExecutionId}
                    </Link>
                  </div>
                ) : null}
                {execution.compensatedByExecutionId ? (
                  <div>
                    <p className="text-xs font-semibold text-ink/45">补偿执行</p>
                    <Link
                      href={`${basePath}/actions/executions/${execution.compensatedByExecutionId}`}
                      className="mt-0.5 block font-mono text-[11px] text-accent underline-offset-2 hover:underline"
                    >
                      {execution.compensatedByExecutionId}
                    </Link>
                  </div>
                ) : null}
                {execution.compensationReason ? (
                  <div>
                    <p className="text-xs font-semibold text-ink/45">补偿原因</p>
                    <p className="mt-0.5 text-xs leading-5 text-ink/60">
                      {execution.compensationReason}
                    </p>
                  </div>
                ) : null}
              </div>
            ) : execution.compensation ? (
              <p className="mt-3 text-sm text-ink/50">
                尚未发起补偿，可在下方填写原因后发起。
              </p>
            ) : (
              <p className="mt-3 text-sm text-ink/50">
                该执行没有补偿关系。
              </p>
            )}
            {execution.compensation ? (
              <div className="mt-4 border-t border-ink/10 pt-4">
                <CompensateButton
                  tenant={tenant}
                  project={project}
                  executionId={execution.id}
                  eligibility={execution.compensation}
                />
              </div>
            ) : null}
          </Panel>

          <Panel>
            <h3 className="text-base font-semibold">撤销</h3>
            {execution.revertsExecutionId ? (
              <p className="mt-3 text-sm text-ink/50">
                本执行是一次通用撤销，原执行：
                <Link
                  href={`${basePath}/actions/executions/${execution.revertsExecutionId}`}
                  className="ml-1 font-mono text-[11px] text-accent underline-offset-2 hover:underline"
                >
                  {execution.revertsExecutionId}
                </Link>
              </p>
            ) : null}
            <RevertButton
              projectId={context.project.id}
              executionId={execution.id}
              status={execution.status}
              revertedByExecutionId={execution.revertedByExecutionId ?? null}
            />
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
                  {execution.approval.riskTier ? (
                    <Badge
                      tone={
                        execution.approval.riskTier === "high" ||
                        execution.approval.riskTier === "critical"
                          ? "danger"
                          : "warning"
                      }
                    >
                      风险 {execution.approval.riskTier}
                    </Badge>
                  ) : null}
                  {execution.approval.stageCount > 1 ? (
                    <Badge tone="accent">
                      第 {execution.approval.currentStage + 1}/
                      {execution.approval.stageCount} 级
                    </Badge>
                  ) : null}
                  {timeoutInfo?.expired ? <Badge tone="danger">已超时</Badge> : null}
                </div>
                {execution.approval.stageCount > 1 ? (
                  <ApprovalStageList
                    stages={execution.approval.stages}
                    currentStage={execution.approval.currentStage}
                  />
                ) : null}
                {execution.approval.status === "pending" ? (
                  <ApprovalSlaBadges
                    remindedAt={execution.approval.stageRemindedAt}
                    escalatedAt={execution.approval.stageEscalatedAt}
                    sla={slaInfo}
                    timeZone={timezone}
                  />
                ) : null}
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
                {execution.approval.requiredUsers.length > 0 ? (
                  <p className="text-xs leading-5 text-ink/55">
                    指定审批人：{execution.approval.requiredUsers.join("、")}
                  </p>
                ) : null}
                {timeoutInfo ? (
                  <p className="text-xs leading-5 text-ink/45">
                    {timeoutText(timeoutInfo, timezone)}
                  </p>
                ) : execution.approval.timeout ? (
                  <p className="text-xs leading-5 text-ink/45">
                    超时窗口 {execution.approval.timeout}（无法解析）
                  </p>
                ) : null}
                {timeoutInfo?.expired && execution.approval.status === "pending" ? (
                  <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-5 text-amber-800">
                    该审批已超过当前阶段的声明窗口。worker 会自动取消超时审批，
                    也可由申请人主动取消；如需继续请重新发起。
                  </p>
                ) : null}
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink/35">
                    投票明细
                  </p>
                  <div className="mt-2">
                    <VoteList votes={execution.approval.votes} timeZone={timezone} />
                  </div>
                </div>
                {execution.approval.decidedAt ? (
                  <p className="text-xs leading-5 text-ink/45">
                    决策时间 {formatDateTime(execution.approval.decidedAt, timezone)}
                  </p>
                ) : null}
                {execution.approval.status === "pending" ? (
                  <ApprovalDecisionButtons
                    tenant={tenant}
                    project={project}
                    executionId={execution.id}
                  />
                ) : (
                  <p className="text-xs leading-5 text-ink/45">
                    该审批已决策，可在下方审计事件中追溯。
                  </p>
                )}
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

function describeDeliveryResponse(response: Record<string, unknown>): string {
  const kind = typeof response.kind === "string" ? response.kind : "delivery";
  if (kind === "postgres") {
    const operation =
      typeof response.operation === "string" ? response.operation : "write";
    const rowcount =
      typeof response.rowcount === "number" ? response.rowcount : 0;
    return `PostgreSQL ${operation} · 影响 ${rowcount} 行`;
  }
  if (kind === "webhook") {
    const status =
      typeof response.status === "number" ? ` HTTP ${response.status}` : "";
    const mock = response.mock ? " · mock" : "";
    return `Webhook${status}${mock}`;
  }
  if (kind === "event" || kind === "notification") {
    return `内部 ${kind} 事件，无需外部确认`;
  }
  return kind;
}

function OutboxStatusBadge({ status }: { status: string }) {
  if (status === "succeeded") {
    return <Badge tone="success">已投递</Badge>;
  }
  if (status === "pending") {
    return <Badge tone="warning">待投递</Badge>;
  }
  if (status === "dead" || status === "failed") {
    return <Badge tone="danger">{status === "dead" ? "DLQ" : "失败"}</Badge>;
  }
  return <Badge>{status}</Badge>;
}

function OutboxMeta({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div>
      <dt className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink/35">
        {label}
      </dt>
      <dd className={`mt-0.5 break-all text-ink/70 ${mono ? "font-mono text-[10px]" : ""}`}>
        {value}
      </dd>
    </div>
  );
}