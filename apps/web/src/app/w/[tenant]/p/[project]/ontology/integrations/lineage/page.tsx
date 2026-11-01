import Link from "next/link";

import { LineageBoard } from "@/components/ontology/integrations/LineageBoard";
import { Badge, PageHeader } from "@/components/ontology/ui";
import { fetchLineage } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type LineagePageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function LineagePage({ params }: LineagePageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const lineage = await fetchLineage(context.project.id);

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Data integration"
        title="数据血缘"
        description="追溯每个对象类型的数据来源：连接 → 数据集 → 对象映射 → 动作。页面读取实时记录，可直接看到行数、字段数、最近同步与未映射对象。"
        actions={
          <>
            <Badge tone="accent">{lineage.summary.connections} 连接</Badge>
            <Badge>{lineage.summary.datasets} 数据集</Badge>
            <Badge>{lineage.summary.mappedObjectTypes} 已映射对象</Badge>
            <Link
              href={`${basePath}/integrations`}
              className="rounded-full border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 transition hover:border-accent/30 hover:text-accent"
            >
              返回数据集成
            </Link>
          </>
        }
      />

      <LineageBoard lineage={lineage} />
    </div>
  );
}
