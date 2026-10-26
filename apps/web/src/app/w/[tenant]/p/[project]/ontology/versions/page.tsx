import Link from "next/link";

import { Badge, EmptyState, PageHeader, StatusBadge } from "@/components/ontology/ui";
import { formatChangeSummary, formatDateTime } from "@/lib/format";
import { getDevContext, getVersions } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type VersionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function VersionsPage({ params }: VersionsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const versions = await getVersions(context.project.id);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Version history"
        title="版本历史"
        description="版本列表同时包含 published 和 draft；revision 用于草稿乐观锁。当前页面只读，不提供发布或回滚操作。"
        actions={<Badge>{versions.length} 个版本</Badge>}
      />

      {versions.length === 0 ? (
        <EmptyState
          title="还没有 ontology 版本"
          description="运行 make seed 创建 demo 项目并发布 v1，即可在这里看到版本记录。"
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
        <div className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="bg-ink/[0.02] text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="px-5 py-4 font-medium">版本</th>
                  <th className="px-5 py-4 font-medium">状态</th>
                  <th className="px-5 py-4 font-medium">Revision</th>
                  <th className="px-5 py-4 font-medium">创建时间</th>
                  <th className="px-5 py-4 font-medium">发布时间</th>
                  <th className="px-5 py-4 font-medium">变更摘要</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {versions.map((version) => (
                  <tr key={version.id} className="align-top">
                    <td className="px-5 py-4 font-semibold">v{version.version}</td>
                    <td className="px-5 py-4">
                      <StatusBadge status={version.status} />
                    </td>
                    <td className="px-5 py-4 font-mono text-xs text-ink/60">
                      {version.revision}
                    </td>
                    <td className="px-5 py-4 text-xs text-ink/55">
                      {formatDateTime(version.createdAt)}
                    </td>
                    <td className="px-5 py-4 text-xs text-ink/55">
                      {formatDateTime(version.publishedAt)}
                    </td>
                    <td className="max-w-md px-5 py-4 text-xs leading-5 text-ink/55">
                      {formatChangeSummary(version.changeSummary)}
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
