import { DocumentSearch } from "@/components/ontology/DocumentSearch";
import { PageHeader } from "@/components/ontology/ui";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type DocumentsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ q?: string }>;
};

export default async function DocumentsPage({ params, searchParams }: DocumentsPageProps) {
  const { tenant, project } = await params;
  const { q } = await searchParams;
  const context = await getDevContext(tenant, project);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="AI operations"
        title="文档智能"
        description="文本类附件按字符窗口分块并生成向量索引；检索结果返回命中片段与来源文档。"
      />
      <DocumentSearch projectId={context.project.id} initialQuery={q ?? ""} />
    </div>
  );
}
