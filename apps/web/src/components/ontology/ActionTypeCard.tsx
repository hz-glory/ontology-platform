import Link from "next/link";

import type { ActionTypeIndex } from "@/lib/api";
import { formatDataType } from "@/lib/format";

import { Badge, InlineCode, StatusBadge } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";

function riskTone(riskTier?: string): Tone {
  if (riskTier === "high" || riskTier === "critical") {
    return "danger";
  }
  if (riskTier === "medium") {
    return "warning";
  }
  if (riskTier === "low") {
    return "success";
  }
  return "neutral";
}

export function ActionTypeCard({
  actionType,
  detailHref,
}: {
  actionType: ActionTypeIndex;
  detailHref?: string;
}) {
  const config = actionType.config;
  const parameters = config.parameters ?? [];
  const criteria = config.submissionCriteria ?? [];
  const rules = config.rules ?? [];
  const sideEffects = config.sideEffects ?? [];
  const governance = config.governance;
  const executePermissions = config.permissions?.execute;
  const roles = executePermissions?.roles ?? [];
  const groups = executePermissions?.groups ?? [];
  const title = config.displayName ?? actionType.apiName;

  return (
    <article className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
      <details className="group">
        <summary className="cursor-pointer list-none px-5 py-4 transition hover:bg-ink/[0.02]">
          <span className="flex flex-col gap-3 md:flex-row md:items-start md:justify-between">
            <span className="min-w-0">
              <span className="flex flex-wrap items-center gap-2">
                {detailHref ? (
                  <Link
                    href={detailHref}
                    onClick={(event) => event.stopPropagation()}
                    className="text-lg font-semibold hover:text-accent"
                  >
                    {title}
                  </Link>
                ) : (
                  <span className="text-lg font-semibold">{title}</span>
                )}
                <InlineCode>{actionType.apiName}</InlineCode>
                <StatusBadge status={config.status} />
              </span>
              <span className="mt-2 block text-sm leading-6 text-ink/60">
                {config.description ?? "暂无描述"}
              </span>
              <span className="mt-3 flex flex-wrap gap-2">
                <Badge tone={actionType.targetObjectType ? "accent" : "warning"}>
                  {actionType.targetObjectType
                    ? `目标 · ${actionType.targetObjectType}`
                    : "多目标 / 未指定"}
                </Badge>
                <Badge>{parameters.length} 个参数</Badge>
                <Badge>{criteria.length} 条提交条件</Badge>
                <Badge>{rules.length} 条规则</Badge>
                {governance?.riskTier ? (
                  <Badge tone={riskTone(governance.riskTier)}>
                    风险 · {governance.riskTier}
                  </Badge>
                ) : null}
                {governance?.autonomy?.requiresHumanApproval ? (
                  <Badge tone="warning">需人工审批</Badge>
                ) : null}
              </span>
            </span>
            <span
              aria-hidden
              className="hidden text-xl text-ink/30 transition-transform group-open:rotate-180 md:block"
            >
              ⌄
            </span>
          </span>
        </summary>

        <div className="space-y-6 border-t border-ink/10 bg-ink/[0.015] px-5 py-5">
          <section>
            <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
              参数
            </h4>
            {parameters.length === 0 ? (
              <p className="mt-3 text-sm text-ink/50">这个动作没有参数。</p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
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
                          <div className="font-medium">
                            {parameter.displayName ?? parameter.name}
                          </div>
                          <InlineCode>{parameter.name}</InlineCode>
                        </td>
                        <td className="py-3 pr-4 text-ink/65">
                          {formatDataType(parameter.dataType)}
                        </td>
                        <td className="py-3 pr-4">
                          {parameter.required ? (
                            <Badge tone="accent">必填</Badge>
                          ) : (
                            <span className="text-ink/35">—</span>
                          )}
                        </td>
                        <td className="py-3 text-ink/55">{parameter.description ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section>
            <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
              提交条件
            </h4>
            {criteria.length === 0 ? (
              <p className="mt-3 text-sm text-ink/50">没有声明提交条件。</p>
            ) : (
              <ul className="mt-3 space-y-2">
                {criteria.map((criterion, index) => (
                  <li
                    key={`${criterion.expression ?? "criterion"}-${index}`}
                    className="rounded-xl border border-ink/10 bg-white px-4 py-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={criterion.severity === "warning" ? "warning" : "danger"}>
                        {criterion.severity ?? "error"}
                      </Badge>
                      <span className="text-sm font-medium">
                        {criterion.message ?? "未提供说明"}
                      </span>
                    </div>
                    {criterion.expression ? (
                      <code className="mt-2 block overflow-x-auto rounded bg-ink/5 px-3 py-2 font-mono text-xs text-ink/70">
                        {criterion.expression}
                      </code>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <div className="grid gap-6 lg:grid-cols-2">
            <section>
              <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
                规则
              </h4>
              {rules.length === 0 ? (
                <p className="mt-3 text-sm text-ink/50">没有声明规则。</p>
              ) : (
                <ul className="mt-3 space-y-2">
                  {rules.map((rule, index) => (
                    <li
                      key={`${rule.type ?? "rule"}-${index}`}
                      className="flex flex-wrap items-center gap-2 rounded-xl border border-ink/10 bg-white px-4 py-3 text-sm"
                    >
                      <Badge tone="accent">{rule.type ?? "rule"}</Badge>
                      {rule.object ?? rule.objectType ? (
                        <span className="text-ink/60">
                          {rule.objectType ?? rule.object}
                        </span>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section>
              <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
                副作用
              </h4>
              {sideEffects.length === 0 ? (
                <p className="mt-3 text-sm text-ink/50">没有声明副作用。</p>
              ) : (
                <ul className="mt-3 space-y-2">
                  {sideEffects.map((effect, index) => (
                    <li
                      key={`${effect.type ?? "effect"}-${index}`}
                      className="rounded-xl border border-ink/10 bg-white px-4 py-3 text-sm"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge>{effect.type ?? "effect"}</Badge>
                        {effect.delivery ? <Badge>{effect.delivery}</Badge> : null}
                      </div>
                      {effect.topic || effect.template ? (
                        <p className="mt-2 break-all text-xs text-ink/55">
                          {effect.topic ?? effect.template}
                        </p>
                      ) : null}
                      {effect.type === "postgres" ? (
                        <p className="mt-2 break-all font-mono text-xs text-ink/55">
                          {effect.connection ?? "connection"} · {effect.operation ?? "upsert"} ·{" "}
                          {[effect.schema, effect.table ?? effect.procedure]
                            .filter(Boolean)
                            .join(".")}
                        </p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>

          <section className="grid gap-4 md:grid-cols-2">
            <div className="rounded-xl border border-ink/10 bg-white px-4 py-3">
              <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
                执行权限
              </h4>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {roles.length === 0 && groups.length === 0 ? (
                  <span className="text-sm text-ink/45">未声明</span>
                ) : null}
                {roles.map((role) => (
                  <Badge key={`role-${role}`} tone="accent">
                    角色 · {role}
                  </Badge>
                ))}
                {groups.map((group) => (
                  <Badge key={`group-${group}`}>组 · {group}</Badge>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-ink/10 bg-white px-4 py-3">
              <h4 className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/40">
                治理
              </h4>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {governance?.riskTier ? (
                  <Badge tone={riskTone(governance.riskTier)}>
                    风险 · {governance.riskTier}
                  </Badge>
                ) : null}
                {governance?.reversible !== undefined ? (
                  <Badge tone={governance.reversible ? "success" : "danger"}>
                    {governance.reversible ? "可逆" : "不可逆"}
                  </Badge>
                ) : null}
                {governance?.autonomy?.maxLevel ? (
                  <Badge>自主等级 · {governance.autonomy.maxLevel}</Badge>
                ) : null}
                {governance?.autonomy?.requiresHumanApproval ? (
                  <Badge tone="warning">人工审批</Badge>
                ) : null}
                {!governance?.riskTier &&
                governance?.reversible === undefined &&
                !governance?.autonomy?.maxLevel &&
                !governance?.autonomy?.requiresHumanApproval ? (
                  <span className="text-sm text-ink/45">未声明</span>
                ) : null}
              </div>
            </div>
          </section>
        </div>
      </details>
    </article>
  );
}
