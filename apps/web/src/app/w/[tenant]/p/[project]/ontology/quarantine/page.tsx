import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { QuarantineActions } from "@/components/ontology/quarantine/QuarantineActions";
import { fetchQuarantine } from "@/lib/api";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type QuarantinePageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function QuarantinePage({ params }: QuarantinePageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const records = await fetchQuarantine(context.project.id).catch(() => []);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · Quality"
        title="质量隔离区"
        description="被 enforcement=quarantine 规则拦截的对象写入在此集中复核；修正源数据后重试，或丢弃不可修复的记录。"
        actions={<Badge tone={records.length > 0 ? "warning" : "neutral"}>{records.length} 待处理</Badge>}
      />

      {records.length === 0 ? (
        <EmptyState
          title="没有待处理记录"
          description="当前没有因质量规则被隔离的对象写入。在对象类型上声明 qualityRules 并设置 enforcement 即可启用门禁。"
        />
      ) : (
        <div className="space-y-3">
          {records.map((record) => (
            <Panel key={record.id}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold">
                      {record.objectType} · {record.primaryKey ?? "(no key)"}
                    </h3>
                    <Badge tone="accent">{record.source}</Badge>
                  </div>
                  <p className="mt-1 font-mono text-[10px] text-ink/35">{record.id}</p>
                </div>
                <QuarantineActions projectId={context.project.id} recordId={record.id} />
              </div>
              <ul className="mt-3 space-y-1">
                {record.violations.map((violation, index) => (
                  <li
                    key={index}
                    className="rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900"
                  >
                    <span className="font-semibold">{violation.rule}</span> · {violation.property} · {violation.kind}
                    <span className="ml-2 text-amber-900/70">{violation.message}</span>
                  </li>
                ))}
              </ul>
              <details className="mt-3">
                <summary className="cursor-pointer text-xs text-ink/50">查看原始数据</summary>
                <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-ink/5 p-3 text-[11px] leading-5">
                  {JSON.stringify(record.data, null, 2)}
                </pre>
              </details>
            </Panel>
          ))}
        </div>
      )}
    </div>
  );
}
