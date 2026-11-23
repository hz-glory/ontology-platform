import { GlobalSearch } from "@/components/ontology/GlobalSearch";
import { PageHeader } from "@/components/ontology/ui";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type SearchPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ q?: string | string[] }>;
};

export default async function SearchPage({ params, searchParams }: SearchPageProps) {
  const { tenant, project } = await params;
  const sp = await searchParams;
  const initialQuery = Array.isArray(sp.q) ? sp.q[0] ?? "" : sp.q ?? "";
  const context = await getDevContext(tenant, project);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Discovery"
        title="全局搜索"
        description="一次搜索跨对象实例与已发布本体定义，快速定位记录、类型与可执行动作。"
      />
      <GlobalSearch
        tenant={context.tenant.slug}
        project={context.project.slug}
        projectId={context.project.id}
        initialQuery={initialQuery}
      />
    </div>
  );
}
