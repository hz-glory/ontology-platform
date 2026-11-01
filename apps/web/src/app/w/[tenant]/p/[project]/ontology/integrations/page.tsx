import Link from "next/link";

import { IntegrationWorkbench } from "@/components/ontology/integrations/IntegrationWorkbench";import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import {
  fetchConnections,
  fetchDatasets,
  fetchObjectMappings,
  fetchSyncRuns,
} from "@/lib/api";
import type { SyncRun } from "@/lib/api";
import {
  getDevContext,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type IntegrationsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function IntegrationsPage({ params }: IntegrationsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const projectId = context.project.id;

  const [connections, datasets, mappings, objectTypes, linkTypes] = await Promise.all([
    fetchConnections(projectId),
    fetchDatasets(projectId),
    fetchObjectMappings(projectId),
    loadPublishedObjectTypes(projectId),
    loadPublishedLinkTypes(projectId),
  ]);

  const runsByMapping: Record<string, SyncRun[]> = {};
  await Promise.all(
    mappings.items.map(async (mapping) => {
      try {
        const page = await fetchSyncRuns(projectId, mapping.id, { limit: 5 });
        runsByMapping[mapping.id] = page.items;
      } catch {
        runsByMapping[mapping.id] = [];
      }
    }),
  );

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Data integration"
        title="数据集成"
        description="把 ERP/MES/CRM/HRM 源表或 API 绑定到已发布本体。连接 → 数据集 → 映射 → 校验/预览 → 同步 → 对象浏览。当前执行 PostgreSQL 与 REST/JSON（GET）；CSV/文件连接器与质量指标在 D2 后续接入。"
        actions={
          <>
            <Badge tone="accent">{connections.items.length} 连接</Badge>
            <Badge>{datasets.items.length} 数据集</Badge>
            <Badge>{mappings.items.length} 映射</Badge>
            <Link
              href={`${basePath}/integrations/lineage`}
              className="rounded-full border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 transition hover:border-accent/30 hover:text-accent"
            >
              血缘视图 →
            </Link>
          </>
        }
      />

      {objectTypes.length === 0 ? (
        <EmptyState
          title="当前项目还没有已发布本体"
          description="先安装模板或发布本体，再配置数据集映射。"
        />
      ) : (
        <IntegrationWorkbench
          tenant={context.tenant.slug}
          project={context.project.slug}
          basePath={basePath}
          connections={connections.items}
          datasets={datasets.items}
          mappings={mappings.items}
          objectTypes={objectTypes}
          linkTypes={linkTypes}
          runsByMapping={runsByMapping}
        />
      )}
    </div>
  );
}
