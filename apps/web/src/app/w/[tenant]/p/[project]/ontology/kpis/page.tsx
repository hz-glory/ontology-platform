import Link from "next/link";

import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchKpis, isApiError } from "@/lib/api";
import type { KpiValue } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type KpiPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

const BREAKDOWN_LABELS: Record<string, string> = {
  availability: "可用率",
  performance: "绩效",
  quality: "质量",
};

export default async function KpiPage({ params }: KpiPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  let kpis: KpiValue[] = [];
  let error: string | null = null;
  try {
    kpis = (await fetchKpis(context.project.id)).kpis;
  } catch (caught) {
    error = isApiError(caught) ? caught.message : "无法读取指标数据。";
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Operational KPIs"
        title="运营指标"
        description="只读指标视图，直接基于对象数据计算。指标值随对象变化实时更新；演示口径使用近似字段，生产接入时应替换为财务/设备系统的正式口径。"
        actions={<Badge tone="accent">只读 · {kpis.length} 项</Badge>}
      />

      {error ? (
        <EmptyState title="指标读取失败" description={error} />
      ) : kpis.length === 0 ? (
        <EmptyState title="还没有指标" description="发布本体并导入对象数据后，指标会自动出现。" />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {kpis.map((kpi) => (
            <KpiCard key={kpi.apiName} kpi={kpi} basePath={basePath} />
          ))}
        </div>
      )}

      {kpis.length > 0 ? (
        <Panel className="space-y-4">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
              指标口径
            </p>
            <p className="mt-1 text-sm text-ink/60">
              每个指标都绑定对象类型与固定公式，便于在演示中解释数字来源。
            </p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left text-sm">
              <thead className="border-b border-ink/10 text-xs uppercase tracking-[0.12em] text-ink/40">
                <tr>
                  <th className="py-2 pr-4 font-semibold">指标</th>
                  <th className="py-2 pr-4 font-semibold">公式</th>
                  <th className="py-2 pr-4 font-semibold">数据来源</th>
                  <th className="py-2 pr-4 font-semibold">样本</th>
                  <th className="py-2 font-semibold">目标</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {kpis.map((kpi) => (
                  <tr key={kpi.apiName}>
                    <td className="py-3 pr-4 font-medium text-ink">{kpi.displayName}</td>
                    <td className="py-3 pr-4 text-ink/60">{kpi.formula}</td>
                    <td className="py-3 pr-4 text-ink/60">{kpi.objectTypes.join(" · ")}</td>
                    <td className="py-3 pr-4 text-ink/60">{kpi.sampleSize}</td>
                    <td className="py-3 text-ink/60">{formatTarget(kpi)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}
    </div>
  );
}

function KpiCard({ kpi, basePath }: { kpi: KpiValue; basePath: string }) {
  const tone =
    kpi.status === "on_target"
      ? "border-emerald-200 bg-emerald-50/40"
      : kpi.status === "off_target"
        ? "border-amber-200 bg-amber-50/40"
        : "border-ink/10 bg-white";
  const valueClass =
    kpi.status === "on_target"
      ? "text-emerald-700"
      : kpi.status === "off_target"
        ? "text-amber-700"
        : "text-ink/45";
  const percent = Math.min(100, Math.max(0, (kpi.value ?? 0) * 100));
  const source = kpi.objectTypes[0];

  return (
    <div className={`rounded-2xl border p-5 shadow-sm ${tone}`}>
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-ink">{kpi.displayName}</p>
          <p className="mt-1 text-xs text-ink/50">{kpi.description}</p>
        </div>
        <span className="shrink-0 rounded-full border border-ink/10 bg-white px-2.5 py-1 text-[11px] font-medium text-ink/55">
          {statusLabel(kpi.status)}
        </span>
      </div>

      <p className={`mt-4 text-3xl font-semibold tracking-tight ${valueClass}`}>
        {formatKpiValue(kpi)}
      </p>
      <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink/10">
        <div
          className={`h-full rounded-full ${
            kpi.status === "off_target" ? "bg-amber-500" : "bg-accent"
          }`}
          style={{ width: `${percent}%` }}
        />
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink/50">
        <span>{formatTarget(kpi)}</span>
        <span className="text-ink/20">·</span>
        <span>样本 {kpi.sampleSize}</span>
        {source ? (
          <>
            <span className="text-ink/20">·</span>
            <Link
              href={`${basePath}/data/${encodeURIComponent(source)}`}
              className="text-accent hover:underline"
            >
              {source} →
            </Link>
          </>
        ) : null}
      </div>

      {kpi.reason ? <p className="mt-2 text-xs text-ink/40">{kpi.reason}</p> : null}

      {Object.keys(kpi.breakdown).length > 0 ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {Object.entries(kpi.breakdown).map(([key, value]) => (
            <span
              key={key}
              className="rounded-full border border-ink/10 bg-white px-2.5 py-1 text-[11px] text-ink/55"
            >
              {BREAKDOWN_LABELS[key] ?? key} {(value * 100).toFixed(1)}%
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function formatKpiValue(kpi: KpiValue): string {
  if (!kpi.available || kpi.value === null) {
    return "—";
  }
  if (kpi.unit === "percent") {
    return `${(kpi.value * 100).toFixed(1)}%`;
  }
  return kpi.value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function formatTarget(kpi: KpiValue): string {
  if (kpi.target === null) {
    return "无目标";
  }
  const target =
    kpi.unit === "percent"
      ? `${(kpi.target * 100).toFixed(kpi.target * 100 < 10 ? 1 : 0)}%`
      : kpi.target.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  return kpi.direction === "lower" ? `目标 ≤ ${target}` : `目标 ≥ ${target}`;
}

function statusLabel(status: string): string {
  if (status === "on_target") {
    return "达标";
  }
  if (status === "off_target") {
    return "未达标";
  }
  if (status === "no_data") {
    return "暂无数据";
  }
  return "不可用";
}
