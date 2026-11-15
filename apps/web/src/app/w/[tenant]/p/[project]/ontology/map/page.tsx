import Link from "next/link";

import { OntologyMap } from "@/components/ontology/OntologyMap";
import { Badge, EmptyState, PageHeader } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import {
  findVersion,
  getDevContext,
  getVersions,
  loadPublishedActionTypes,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type OntologyMapPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyMapPage({ params }: OntologyMapPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const versions = await getVersions(context.project.id);
  const published = findVersion(versions, "published");
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [objectTypes, linkTypes, actionTypes] = published
    ? await Promise.all([
        loadPublishedObjectTypes(context.project.id),
        loadPublishedLinkTypes(context.project.id),
        loadPublishedActionTypes(context.project.id),
      ])
    : [[], [], []];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Visual ontology"
        title="本体图谱"
        description="以业务对象为节点、关系为连线阅读已发布本体。点击节点查看业务说明、属性、相邻对象和关联动作；点击连线查看方向、基数与连接方式。"
        actions={
          <>
            <Badge tone={published ? "accent" : "warning"}>
              {published ? `published v${published.version}` : "尚无 published"}
            </Badge>
            <Link
              href={`${basePath}/objects`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              对象列表
            </Link>
            <Link
              href={`${basePath}/designer`}
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
            >
              表单设计 →
            </Link>
          </>
        }
      />

      {!published || objectTypes.length === 0 ? (
        <EmptyState
          title="暂无可展示的本体图谱"
          description="当前项目还没有已发布本体。选择一个起始模板一键安装并发布，即可查看对象与关系图。"
          action={
            <div className="flex flex-col items-center gap-3">
              <TemplateBootstrap projectId={context.project.id} />
              <Link href={`${basePath}/editor`} className="text-xs text-ink/50 hover:text-ink">
                前往 YAML 编辑器
              </Link>
            </div>
          }
        />
      ) : (
        <OntologyMap
          objectTypes={objectTypes}
          linkTypes={linkTypes}
          actionTypes={actionTypes}
          basePath={basePath}
          publishedVersion={published.version}
        />
      )}
    </div>
  );
}
