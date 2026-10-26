import Link from "next/link";

import { ActionTypeCard } from "@/components/ontology/ActionTypeCard";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { getDevContext, loadPublishedActionTypes } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ActionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ActionsPage({ params }: ActionsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const actionTypes = await loadPublishedActionTypes(context.project.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema"
        title="动作类型"
        description="动作定义参数、提交条件、规则、副作用、执行权限和治理。展开每一项查看完整契约；当前不执行动作。"
        actions={<Badge>{actionTypes.length} 个动作类型</Badge>}
      />

      {actionTypes.length === 0 ? (
        <EmptyState
          title="暂无可显示的动作类型"
          description="当前项目还没有已发布本体。运行 make seed 后查看 retail 模板的 5 个动作。"
          action={
            <Link
              href="/"
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
            >
              返回首页
            </Link>
          }
        />
      ) : (
        <div className="space-y-3">
          {actionTypes.map((actionType) => (
            <ActionTypeCard key={actionType.apiName} actionType={actionType} />
          ))}
        </div>
      )}
    </div>
  );
}
