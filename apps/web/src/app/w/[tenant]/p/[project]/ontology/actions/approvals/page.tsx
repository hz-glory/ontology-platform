import Link from "next/link";

import { ApprovalDecisionButtons } from "@/components/ontology/actions/ApprovalDecisionButtons";
import {
  Badge,
  EmptyState,
  PageHeader,
  Panel,
  StatusBadge,
} from "@/components/ontology/ui";
import { fetchApprovalInbox, isApiError } from "@/lib/api";
import type { ActionExecutionListResponse } from "@/lib/api";
import {
  ApprovalSlaBadges,
  ApprovalStageList,
  approvalSlaInfo,
  approvalTimeoutInfo,
  timeoutText,
  voteSummary,
} from "@/lib/approval-display";
import { formatDateTime } from "@/lib/format";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ApprovalsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const RISK_TONE: Record<string, "neutral" | "warning" | "danger"> = {
  low: "neutral",
  medium: "warning",
  high: "danger",
  critical: "danger",
};

const HIGH_RISK_TIERS = new Set(["high", "critical"]);

export default async function ApprovalsPage({ params, searchParams }: ApprovalsPageProps) {
  const { tenant, project } = await params;
  const sp = await searchParams;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const limit = clampInt(single(sp.limit), 50, 1, 200);
  const offset = clampInt(single(sp.offset), 0, 0, 1_000_000);

  let page: ActionExecutionListResponse | null = null;
  let failure: string | null = null;
  try {
    page = await fetchApprovalInbox(context.project.id, { limit, offset });
  } catch (error) {
    if (isApiError(error)) {
      failure = `${error.code}: ${error.message}`;
    } else {
      throw error;
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Action runtime"
        title="审批箱"
        description="待审批动作队列。达到法定人数后动作自动继续执行；高风险动作不允许申请人自批。"
        actions={
          <>
            {page ? <Badge>{page.total} 条待审批</Badge> : null}
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              执行日志
            </Link>
          </>
        }
      />

      {failure ? (
        <Panel className="border-rose-200 bg-rose-50/70">
          <p className="font-mono text-sm text-rose-700">{failure}</p>
        </Panel>
      ) : null}

      {page ? (
        page.items.length === 0 ? (
          <EmptyState
            title="审批箱是空的"
            description="带审批网关的动作执行会出现在这里。可以从对象详情页触发一个带审批的动作试试。"
          />
        ) : (
          <div className="space-y-4">
            {page.items.map((execution) => {
              const approval = execution.approval;
              if (!approval) {
                return null;
              }
              const progress = Math.min(
                100,
                Math.round((approval.approvalCount / approval.quorum) * 100),
              );
              const timeoutInfo = approvalTimeoutInfo(
                approval.timeout,
                approval.stageStartedAt ?? execution.createdAt,
              );
              const slaInfo = approvalSlaInfo(
                approval.timeout,
                approval.stageStartedAt ?? execution.createdAt,
              );
              const voted = voteSummary(approval.votes);
              return (
                <Panel key={execution.id}>
                  <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                    <div className="min-w-0 flex-1 space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Link
                          href={`${basePath}/actions/executions/${encodeURIComponent(execution.id)}`}
                          className="text-sm font-semibold hover:text-accent"
                        >
                          {execution.actionType}
                        </Link>
                        <StatusBadge status={approval.status} />
                        {approval.riskTier ? (
                          <Badge tone={RISK_TONE[approval.riskTier] ?? "neutral"}>
                            风险 {approval.riskTier}
                          </Badge>
                        ) : null}
                        {HIGH_RISK_TIERS.has(approval.riskTier ?? "") ? (
                          <Badge tone="danger">禁止自批</Badge>
                        ) : null}
                        {approval.stageCount > 1 ? (
                          <Badge tone="accent">
                            第 {approval.currentStage + 1}/{approval.stageCount} 级
                          </Badge>
                        ) : null}
                        {timeoutInfo?.expired ? (
                          <Badge tone="danger">已超时</Badge>
                        ) : null}
                      </div>
                      <p className="text-xs text-ink/55">
                        申请人 {approval.requestedBy} ·{" "}
                        {formatDateTime(execution.createdAt, timezone)}
                        {execution.target ? (
                          <>
                            {" · 目标 "}
                            <Link
                              href={`${basePath}/data/${encodeURIComponent(
                                execution.target.objectType,
                              )}/${encodeURIComponent(execution.target.primaryKey)}`}
                              className="text-accent hover:underline"
                            >
                              {execution.target.title || execution.target.primaryKey}
                            </Link>
                            <span className="font-mono text-[11px] text-ink/40">
                              {" "}
                              ({execution.target.objectType})
                            </span>
                          </>
                        ) : null}
                      </p>
                      <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-ink/45">
                        {approval.requiredRoles.length > 0 ? (
                          <span>角色：{approval.requiredRoles.join("、")}</span>
                        ) : null}
                        {approval.requiredGroups.length > 0 ? (
                          <span>组：{approval.requiredGroups.join("、")}</span>
                        ) : null}
                        {approval.requiredUsers.length > 0 ? (
                          <span>指定审批人：{approval.requiredUsers.join("、")}</span>
                        ) : null}
                        {timeoutInfo ? (
                          <span>{timeoutText(timeoutInfo, timezone)}</span>
                        ) : approval.timeout ? (
                          <span>超时窗口 {approval.timeout}（无法解析）</span>
                        ) : null}
                        {voted ? <span>{voted}</span> : null}
                      </div>
                      {approval.stageCount > 1 ? (
                        <ApprovalStageList
                          stages={approval.stages}
                          currentStage={approval.currentStage}
                        />
                      ) : null}
                      {approval.status === "pending" ? (
                        <ApprovalSlaBadges
                          remindedAt={approval.stageRemindedAt}
                          escalatedAt={approval.stageEscalatedAt}
                          sla={slaInfo}
                          timeZone={timezone}
                        />
                      ) : null}
                      <div className="max-w-sm">
                        <div className="flex items-center justify-between text-[11px] text-ink/45">
                          <span>
                            审批进度 {approval.approvalCount}/{approval.quorum}
                          </span>
                          <span>{progress}%</span>
                        </div>
                        <div className="mt-1 h-1.5 w-full rounded-full bg-ink/10">
                          <div
                            className="h-1.5 rounded-full bg-emerald-500"
                            style={{ width: `${progress}%` }}
                          />
                        </div>
                      </div>
                    </div>
                    <div className="w-full shrink-0 lg:w-72">
                      <ApprovalDecisionButtons
                        tenant={tenant}
                        project={project}
                        executionId={execution.id}
                      />
                    </div>
                  </div>
                </Panel>
              );
            })}
            <div className="flex flex-col gap-2 border-t border-ink/10 px-1 py-3 text-xs text-ink/50 sm:flex-row sm:items-center sm:justify-between">
              <p>
                第 {page.total === 0 ? 0 : offset + 1}–
                {Math.min(offset + page.items.length, page.total)} 条，共 {page.total} 条
              </p>
              <div className="flex items-center gap-2">
                {offset > 0 ? (
                  <Link
                    href={pageHref(basePath, sp, {
                      limit,
                      offset: Math.max(0, offset - limit),
                    })}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                  >
                    上一页
                  </Link>
                ) : null}
                {offset + page.items.length < page.total ? (
                  <Link
                    href={pageHref(basePath, sp, {
                      limit,
                      offset: offset + limit,
                    })}
                    className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                  >
                    下一页
                  </Link>
                ) : null}
              </div>
            </div>
          </div>
        )
      ) : null}
    </div>
  );
}

function single(value: string | string[] | undefined): string | undefined {
  if (Array.isArray(value)) {
    return value[0];
  }
  return value;
}

function clampInt(
  value: string | undefined,
  fallback: number,
  min: number,
  max: number,
): number {
  if (!value) {
    return fallback;
  }
  const parsed = Number.parseInt(value, 10);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, parsed));
}

function pageHref(
  basePath: string,
  sp: Record<string, string | string[] | undefined>,
  overrides: { limit: number; offset: number },
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(sp)) {
    if (key === "limit" || key === "offset") {
      continue;
    }
    const current = single(value);
    if (current) {
      params.set(key, current);
    }
  }
  params.set("limit", String(overrides.limit));
  params.set("offset", String(overrides.offset));
  return `${basePath}/actions/approvals?${params.toString()}`;
}