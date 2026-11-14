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
import { formatDateTime } from "@/lib/format";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ApprovalsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

const RISK_TONE: Record<string, "neutral" | "warning" | "danger"> = {
  low: "neutral",
  medium: "warning",
  high: "danger",
  critical: "danger",
};

const HIGH_RISK_TIERS = new Set(["high", "critical"]);

export default async function ApprovalsPage({ params }: ApprovalsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let page: ActionExecutionListResponse | null = null;
  let failure: string | null = null;
  try {
    page = await fetchApprovalInbox(context.project.id, { limit: 50 });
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
                      </div>
                      <p className="text-xs text-ink/55">
                        申请人 {approval.requestedBy} ·{" "}
                        {formatDateTime(execution.createdAt)}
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
                        {approval.timeout ? <span>timeout {approval.timeout}</span> : null}
                      </div>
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
                        requestedBy={approval.requestedBy}
                        riskTier={approval.riskTier}
                      />
                    </div>
                  </div>
                </Panel>
              );
            })}
          </div>
        )
      ) : null}
    </div>
  );
}
