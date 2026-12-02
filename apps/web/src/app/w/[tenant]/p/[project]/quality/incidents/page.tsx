import Link from "next/link";

import { QualityIncidentBoard } from "@/components/ontology/quality/QualityIncidentBoard";
import { Badge, PageHeader } from "@/components/ontology/ui";
import { fetchIncidentInvestigation, fetchQualityIncidents } from "@/lib/api";
import {
  getDevContext,
  loadPublishedActionTypes,
  ontologyBasePath,
  qualityPath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type IncidentPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<{ inspection?: string }>;
};

export default async function QualityIncidentPage({ params, searchParams }: IncidentPageProps) {
  const { tenant, project } = await params;
  const { inspection } = await searchParams;
  const context = await getDevContext(tenant, project);
  const inspectionKey = inspection?.trim() || "QI-00001";
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  const [investigation, incidents, actionTypes] = await Promise.all([
    fetchIncidentInvestigation(context.project.id, inspectionKey).catch(() => null),
    fetchQualityIncidents(context.project.id).catch(() => []),
    loadPublishedActionTypes(context.project.id).catch(() => []),
  ]);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Quality incident"
        title="质量事故闭环"
        description="从失败检验出发，串联缺陷、批次、工单与设备；按受治理动作完成立案 → 隔离 → 复检放行 → 关闭，并保留审计与证据。"
        actions={
          <>
            <Badge tone="accent">QUALITY · INCIDENT</Badge>
            <Link
              href={qualityPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回质量调查台
            </Link>
            <Link
              href={`${basePath}/actions/executions`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              执行日志
            </Link>
          </>
        }
      />

      {investigation ? (
        <QualityIncidentBoard
          tenant={tenant}
          project={project}
          basePath={basePath}
          inspectionKey={inspectionKey}
          investigation={investigation}
          incidents={incidents}
          actionTypes={actionTypes}
          timezone={context.tenant.timezone || "UTC"}
        />
      ) : (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 p-6 text-sm text-rose-700">
          无法读取检验 {inspectionKey} 的调查上下文。请确认已发布制造本体并导入演示数据。
        </div>
      )}
    </div>
  );
}
