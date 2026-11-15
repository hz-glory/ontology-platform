import Link from "next/link";

import { Badge, EmptyState, InlineCode, PageHeader, StatusBadge } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import { formatCardinality } from "@/lib/format";
import { getDevContext, loadPublishedLinkTypes } from "@/lib/ontology";
import type { LinkTypeIndex } from "@/lib/api";

export const dynamic = "force-dynamic";

type LinksPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

function joinLabel(link: LinkTypeIndex): string {
  const foreignKey = link.config.foreignKey;
  if (foreignKey) {
    return `${foreignKey.fromProperty ?? "?"} → ${foreignKey.toProperty ?? "?"}`;
  }
  const join = link.config.join;
  if (join) {
    return `${join.fromProperty ?? "?"} → ${join.toProperty ?? "?"}`;
  }
  return "—";
}

export default async function LinksPage({ params }: LinksPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const linkTypes = await loadPublishedLinkTypes(context.project.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema"
        title="关系类型"
        description="关系类型描述对象之间的 from / to、基数，以及外键或 join 映射。当前只读。"
        actions={<Badge>{linkTypes.length} 个关系类型</Badge>}
      />

      {linkTypes.length === 0 ? (
        <EmptyState
          title="暂无可显示的关系类型"
          description="当前项目还没有已发布本体。选择一个起始模板一键安装并发布，即可查看关系类型。"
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
        <div className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="bg-ink/[0.02] text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="px-5 py-4 font-medium">关系</th>
                  <th className="px-5 py-4 font-medium">From</th>
                  <th className="px-5 py-4 font-medium">To</th>
                  <th className="px-5 py-4 font-medium">基数</th>
                  <th className="px-5 py-4 font-medium">外键 / Join</th>
                  <th className="px-5 py-4 font-medium">状态</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {linkTypes.map((link) => (
                  <tr key={link.apiName} className="align-top">
                    <td className="px-5 py-4">
                      <p className="font-medium">
                        {link.config.displayName ?? link.apiName}
                      </p>
                      <InlineCode>{link.apiName}</InlineCode>
                      <p className="mt-2 max-w-sm text-xs leading-5 text-ink/50">
                        {link.config.description ?? "暂无描述"}
                      </p>
                    </td>
                    <td className="px-5 py-4">
                      <InlineCode>{link.fromType}</InlineCode>
                    </td>
                    <td className="px-5 py-4">
                      <InlineCode>{link.toType}</InlineCode>
                    </td>
                    <td className="px-5 py-4">
                      <Badge tone="accent">{formatCardinality(link.cardinality)}</Badge>
                    </td>
                    <td className="px-5 py-4 text-xs text-ink/60">{joinLabel(link)}</td>
                    <td className="px-5 py-4">
                      <StatusBadge status={link.config.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
