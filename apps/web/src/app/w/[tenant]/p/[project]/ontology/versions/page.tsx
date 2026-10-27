import Link from "next/link";

import { VersionHistory } from "@/components/ontology/VersionHistory";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { findVersion, getDevContext, getVersions } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type VersionsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function VersionsPage({ params }: VersionsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const versions = await getVersions(context.project.id);
  const draft = findVersion(versions, "draft");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Version history"
        title="版本历史"
        description="版本列表包含 published 和 draft；revision 用于草稿乐观锁。已发布版本可回滚为新的当前 draft，确认后再发布。"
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
        <VersionHistory
          tenant={context.tenant.slug}
          project={context.project.slug}
          versions={versions}
          draftRevision={draft?.revision ?? null}
        />
      )}
    </div>
  );
}
