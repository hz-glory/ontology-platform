import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, InlineCode, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { formatDataType } from "@/lib/format";
import { getDevContext, loadPublishedActionTypes, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ActionTypePageProps = {
  params: Promise<{ tenant: string; project: string; actionType: string }>;
};

export default async function ActionTypeDetailPage({ params }: ActionTypePageProps) {
  const { tenant, project, actionType: apiName } = await params;
  const context = await getDevContext(tenant, project);
  const actionTypes = await loadPublishedActionTypes(context.project.id);
  const actionType = actionTypes.find((candidate) => candidate.apiName === apiName);
  if (!actionType) notFound();

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const config = actionType.config;
  const parameters = config.parameters ?? [];
  const criteria = config.submissionCriteria ?? [];
  const rules = config.rules ?? [];
  const sideEffects = config.sideEffects ?? [];
  const governance = config.governance;
  const approval = governance?.autonomy?.approval;
  const objectRefs = parameters
    .filter((parameter) => parameter.dataType?.type === "objectRef")
    .map((parameter) => parameter.dataType?.objectType)
    .filter((value): value is string => Boolean(value));
  const exportBase = `/api/backend/v1/projects/${context.project.id}/ontology/export`;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema · action type"
        title={config.displayName ?? apiName}
        description={config.description ?? "暂无描述"}
        actions={
          <>
            <StatusBadge status={config.status} />
            <InlineCode>{apiName}</InlineCode>
            {governance?.riskTier ? <Badge tone="warning">风险 · {governance.riskTier}</Badge> : null}
            {approval ? <Badge tone="accent">需人工审批</Badge> : null}
          </>
        }
      />

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Panel>
          <p className="text-xs text-ink/45">目标对象</p>
          <p className="mt-1 font-mono text-sm">
            {actionType.targetObjectType ?? "多目标 / 未指定"}
          </p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">规则 / 副作用</p>
          <p className="mt-1 text-sm font-semibold">
            {rules.length} 条规则 · {sideEffects.length} 条副作用
          </p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">提交条件</p>
          <p className="mt-1 text-sm font-semibold">{criteria.length} 条</p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">Schema 导出</p>
          <div className="mt-1 flex gap-3 text-xs font-semibold text-accent">
            <a href={`${exportBase}?format=yaml`}>YAML</a>
            <a href={`${exportBase}?format=json`}>JSON</a>
          </div>
        </Panel>
      </section>

      <Panel>
        <h2 className="text-base font-semibold">参数</h2>
        {parameters.length === 0 ? (
          <p className="mt-3 text-sm text-ink/50">这个动作没有参数。</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[620px] text-left text-sm">
              <thead className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="pb-3 pr-4 font-medium">参数</th>
                  <th className="pb-3 pr-4 font-medium">类型</th>
                  <th className="pb-3 pr-4 font-medium">必填</th>
                  <th className="pb-3 font-medium">说明</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {parameters.map((parameter) => (
                  <tr key={parameter.name} className="align-top">
                    <td className="py-3 pr-4">
                      <div className="font-medium">{parameter.displayName ?? parameter.name}</div>
                      <InlineCode>{parameter.name}</InlineCode>
                    </td>
                    <td className="py-3 pr-4 text-ink/65">{formatDataType(parameter.dataType)}</td>
                    <td className="py-3 pr-4">
                      {parameter.required ? <Badge tone="accent">必填</Badge> : "—"}
                    </td>
                    <td className="py-3 text-ink/55">{parameter.description ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel>
          <h2 className="text-base font-semibold">治理</h2>
          <div className="mt-3 flex flex-wrap gap-2 text-xs">
            <Badge>风险 {governance?.riskTier ?? "未声明"}</Badge>
            <Badge>模式 {governance?.autonomy?.maxLevel ?? "未声明"}</Badge>
            {approval?.stages && approval.stages.length > 1 ? (
              <Badge tone="accent">{approval.stages.length} 级串行审批</Badge>
            ) : null}
            {governance?.compensation ? (
              <Badge tone="warning">
                补偿 {governance.compensation.action} · {governance.compensation.window ?? "无窗口"}
              </Badge>
            ) : null}
          </div>
          <p className="mt-3 text-xs leading-5 text-ink/50">
            执行权限：角色 {config.permissions?.execute?.roles?.join("、") || "—"} · 组{" "}
            {config.permissions?.execute?.groups?.join("、") || "—"}
          </p>
        </Panel>
        <Panel>
          <h2 className="text-base font-semibold">引用</h2>
          <p className="mt-3 text-xs leading-5 text-ink/55">
            目标对象：
            {actionType.targetObjectType ? (
              <Link
                href={`${basePath}/objects/${encodeURIComponent(actionType.targetObjectType)}`}
                className="ml-1 font-mono text-accent hover:underline"
              >
                {actionType.targetObjectType}
              </Link>
            ) : (
              " 多目标 / 未指定"
            )}
          </p>
          <p className="mt-2 text-xs leading-5 text-ink/55">
            参数对象引用：
            {objectRefs.length > 0
              ? objectRefs.map((name) => (
                  <Link
                    key={name}
                    href={`${basePath}/objects/${encodeURIComponent(name)}`}
                    className="ml-1 font-mono text-accent hover:underline"
                  >
                    {name}
                  </Link>
                ))
              : " 无"}
          </p>
        </Panel>
      </div>

      <Panel>
        <h2 className="text-base font-semibold">提交条件</h2>
        {criteria.length === 0 ? (
          <p className="mt-3 text-sm text-ink/50">没有声明提交条件。</p>
        ) : (
          <ul className="mt-3 space-y-2">
            {criteria.map((criterion, index) => (
              <li key={`${criterion.expression ?? "criterion"}-${index}`} className="rounded-xl border border-ink/10 px-4 py-3 text-xs">
                <Badge tone={criterion.severity === "warning" ? "warning" : "danger"}>
                  {criterion.severity ?? "error"}
                </Badge>
                <span className="ml-2">{criterion.message ?? "未提供说明"}</span>
                <pre className="mt-2 overflow-x-auto rounded bg-ink/[0.03] p-2 font-mono text-[11px]">
                  {criterion.expression ?? "—"}
                </pre>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel>
          <h2 className="text-base font-semibold">规则</h2>
          <pre className="mt-3 max-h-80 overflow-auto rounded-xl bg-ink/[0.03] p-3 font-mono text-[11px]">
            {JSON.stringify(rules, null, 2)}
          </pre>
        </Panel>
        <Panel>
          <h2 className="text-base font-semibold">副作用</h2>
          <pre className="mt-3 max-h-80 overflow-auto rounded-xl bg-ink/[0.03] p-3 font-mono text-[11px]">
            {JSON.stringify(sideEffects, null, 2)}
          </pre>
        </Panel>
      </div>

      <Link href={`${basePath}/actions`} className="text-xs font-semibold text-accent">
        ← 返回动作目录
      </Link>
    </div>
  );
}
