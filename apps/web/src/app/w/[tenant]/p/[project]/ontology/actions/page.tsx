import Link from "next/link";

import { ActionTypeCard } from "@/components/ontology/ActionTypeCard";
import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import {
  getDevContext,
  loadPublishedActionTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import { objectTypeLabel } from "@/lib/object-data";

export const dynamic = "force-dynamic";

type ActionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ActionsPage({ params }: ActionsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const [actionTypes, objectTypes] = await Promise.all([
    loadPublishedActionTypes(context.project.id),
    loadPublishedObjectTypes(context.project.id),
  ]);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const groups = new Map<string, typeof actionTypes>();
  for (const actionType of actionTypes) {
    const key = actionType.targetObjectType ?? "__unbound__";
    const bucket = groups.get(key);
    if (bucket) {
      bucket.push(actionType);
    } else {
      groups.set(key, [actionType]);
    }
  }
  const orderedGroups = [...groups.entries()].sort(([left], [right]) => {
    if (left === "__unbound__") {
      return 1;
    }
    if (right === "__unbound__") {
      return -1;
    }
    return left.localeCompare(right);
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema"
        title="动作目录"
        description="按目标对象分组的动作契约。展开查看参数、提交条件、规则、副作用与治理；执行入口在对象详情页，先预览再提交。"
        actions={
          <>
            <Badge>{actionTypes.length} 个动作类型</Badge>
            <Link
              href={`${basePath}/actions/approvals`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              审批箱
            </Link>
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              执行日志
            </Link>
          </>
        }
      />

      {actionTypes.length === 0 ? (
        <EmptyState
          title="暂无可显示的动作类型"
          description="当前项目还没有已发布本体。选择一个起始模板一键安装并发布，即可创建动作。"
          action={
            <div className="flex flex-col items-center gap-3">
              <TemplateBootstrap projectId={context.project.id} />
              <Link href="/" className="text-xs text-ink/50 hover:text-ink">
                返回首页
              </Link>
            </div>
          }
        />
      ) : (
        <div className="space-y-6">
          {orderedGroups.map(([target, items]) => {
            const objectType = objectTypes.find(
              (candidate) => candidate.apiName === target,
            );
            const label =
              target === "__unbound__"
                ? "多目标 / 未指定"
                : objectType
                  ? objectTypeLabel(objectType)
                  : target;
            return (
              <Panel key={target}>
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-base font-semibold">{label}</h3>
                  {target !== "__unbound__" ? (
                    <Link
                      href={`${basePath}/data/${encodeURIComponent(target)}`}
                      className="font-mono text-[11px] text-accent hover:underline"
                    >
                      {target}
                    </Link>
                  ) : null}
                  <Badge>{items.length} 个动作</Badge>
                </div>
                <p className="mt-1 text-xs leading-5 text-ink/45">
                  {target === "__unbound__"
                    ? "这些动作没有唯一的对象引用参数，暂不提供对象详情入口。"
                    : "打开任一对象详情，即可在该对象上预览并执行这些动作。"}
                </p>
                <div className="mt-4 space-y-3">
                  {items.map((actionType) => (
                    <ActionTypeCard
                      key={actionType.apiName}
                      actionType={actionType}
                      detailHref={`${basePath}/actions/${encodeURIComponent(actionType.apiName)}`}
                    />
                  ))}
                </div>
              </Panel>
            );
          })}
        </div>
      )}
    </div>
  );
}
