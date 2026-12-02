import Link from "next/link";
import type { ReactNode } from "react";

import { BusinessHeader, LiveBadge } from "@/components/business/BusinessHeader";
import { CopilotDock } from "@/components/copilot/CopilotDock";
import { ActionLauncher } from "@/components/ontology/actions/ActionLauncher";
import { Badge, EmptyState, MetricCard, Panel } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";
import type { ActionTypeIndex } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { SharedPropertyType } from "@/lib/object-data";
import {
  controlTowerPath,
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedActionTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
  orderListPath,
} from "@/lib/ontology";
import { statusLabel } from "@/lib/order-360";
import { loadQualityWorkbench } from "@/lib/quality-workbench";
import type {
  QualityActionCandidate,
  QualityHypothesis,
  QualityLevel,
  QualitySlice,
} from "@/lib/quality-workbench";

export const dynamic = "force-dynamic";

type QualityPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

const TYPE_LABELS: Record<string, string> = {
  QualityInspection: "质量检验",
  Defect: "缺陷",
  Batch: "批次",
  WorkOrder: "工单",
  ProductionReport: "生产报工",
  Machine: "设备",
  Employee: "员工",
  Shift: "班次",
  Certification: "资质证书",
  Skill: "技能",
};

const RESULT_ORDER = ["pass", "conditional", "fail"];

const LEVEL_STYLES: Record<
  QualityLevel,
  { tone: Tone; bar: string; label: string }
> = {
  critical: { tone: "danger", bar: "border-l-rose-600", label: "严重" },
  high: { tone: "danger", bar: "border-l-rose-400", label: "高" },
  medium: { tone: "warning", bar: "border-l-amber-400", label: "中" },
  low: { tone: "neutral", bar: "border-l-slate-300", label: "低" },
};

const COPILOT_SUGGESTIONS = [
  'call list_object_types {}，列出本体中的对象类型',
  'call query_objects {"objectType": "Defect", "limit": 5}，总结缺陷分布与常见根因',
  'call semantic_search {"objectType": "Defect", "query": "表面划伤相关的缺陷", "limit": 5}，按语义查找相似缺陷',
  'call list_actions {}，说明有哪些受治理的可用动作',
];

export default async function QualityWorkbenchPage({ params }: QualityPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const projectId = context.project.id;
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const objectTypes = await loadPublishedObjectTypes(projectId);
  const available = new Set(objectTypes.map((objectType) => objectType.apiName));

  if (!available.has("QualityInspection")) {
    return (
      <div className="min-h-screen bg-paper">
        <QualityHeader
          tenantName={context.tenant.name}
          projectName={context.project.name}
          tenantSlug={context.tenant.slug}
          projectSlug={context.project.slug}
          basePath={basePath}
          active="quality"
        />
        <main className="mx-auto max-w-7xl px-6 py-10 md:px-8">
          <EmptyState
            title="当前本体没有质量检验"
            description="质量调查工作台需要已发布本体包含 QualityInspection、Defect、Batch 等对象类型。请切换项目或先在设计器中发布质量模型。"
            action={
              <Link
                href={basePath}
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
              >
                前往本体管理
              </Link>
            }
          />
        </main>
      </div>
    );
  }

  const [data, actionTypes, sharedTypes] = await Promise.all([
    loadQualityWorkbench(projectId, available),
    loadPublishedActionTypes(projectId).catch(() => [] as ActionTypeIndex[]),
    getPublishedSharedPropertyTypes(projectId).catch(
      () => [] as SharedPropertyType[],
    ),
  ]);

  const quarantineAction = actionTypes.find(
    (action) => action.apiName === "QuarantineBatch",
  );
  const maintenanceAction = actionTypes.find(
    (action) => action.apiName === "ScheduleMaintenance",
  );
  const maxDefectQuantity = Math.max(
    1,
    ...data.defectCodes.map((row) => row.quantity),
  );

  return (
    <div className="min-h-screen bg-paper">
      <QualityHeader
        tenantName={context.tenant.name}
        projectName={context.project.name}
        tenantSlug={context.tenant.slug}
        projectSlug={context.project.slug}
        basePath={basePath}
        active="quality"
        actions={
          <>
            <Link
              href={controlTowerPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              运营控制塔
            </Link>
            <Link
              href={orderListPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              订单 360
            </Link>
            <Link
              href={`${basePath}/data/QualityInspection`}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              检验数据
            </Link>
            <Link
              href={`${basePath}/quality/incidents?inspection=QI-00001`}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              事故闭环
            </Link>
            <Link
              href={`${basePath}/actions`}
              className="rounded-lg bg-white px-4 py-2 text-ink transition hover:bg-white/90"
            >
              动作目录 →
            </Link>
          </>
        }
      />

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-10 md:px-8">
        {data.warnings.length > 0 || data.missingTypes.length > 0 ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <p className="text-sm font-semibold text-amber-900">
              部分质量数据不可用（{data.warnings.length + data.missingTypes.length}）
            </p>
            {data.missingTypes.length > 0 ? (
              <p className="mt-2 text-xs leading-5 text-amber-900/70">
                缺少对象类型：
                {data.missingTypes
                  .map((type) => TYPE_LABELS[type] ?? type)
                  .join("、")}
                。相关切片或动作会自动隐藏。
              </p>
            ) : null}
            {data.warnings.length > 0 ? (
              <ul className="mt-2 space-y-1 text-xs leading-5 text-amber-900/70">
                {data.warnings.slice(0, 5).map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            ) : null}
          </Panel>
        ) : null}

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="质量检验"
            value={formatNumber(data.summary.inspections)}
            detail={`${formatNumber(data.summary.pass)} 合格 · ${formatNumber(
              data.summary.conditional,
            )} 有条件 · ${formatNumber(data.summary.failed)} 不合格`}
            tone="accent"
          />
          <MetricCard
            label="非合格率"
            value={formatPercent(data.summary.nonconformanceRate)}
            detail={`${formatNumber(
              data.summary.conditional + data.summary.failed,
            )} 条非合格检验（有条件 + 不合格）`}
            tone={data.summary.nonconformanceRate > 0.15 ? "danger" : "warning"}
          />
          <MetricCard
            label="不良数量"
            value={formatNumber(data.summary.defectCount)}
            detail={`缺陷记录 ${formatNumber(
              data.summary.defectRecords,
            )} 条 · 样本 ${formatNumber(data.summary.sampleCount)} 件`}
            tone="warning"
          />
          <MetricCard
            label="整体不良率"
            value={formatPercent(data.summary.defectRate)}
            detail={`严重缺陷 ${formatNumber(
              data.summary.criticalDefects,
            )} 条 · 已隔离批次 ${formatNumber(data.summary.quarantinedBatches)}`}
            tone={data.summary.defectRate > 0.03 ? "danger" : "neutral"}
          />
        </section>

        <Panel className="border-accent/20 bg-accent/[0.03]">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="accent">调查窗口</Badge>
            <p className="text-sm font-semibold text-ink">
              最近 {formatNumber(data.summary.cohortSize)} 条检验
            </p>
            {data.summary.cohortTruncated ? (
              <Badge tone="warning">
                全量 {formatNumber(data.summary.cohortTotal)} 条，窗口已截断
              </Badge>
            ) : (
              <Badge tone="success">覆盖全部检验</Badge>
            )}
          </div>
          <p className="mt-2 text-xs leading-5 text-ink/55">
            KPI 与缺陷代码/严重度聚合来自全量对象聚合 API；设备、班次、资质与批次切片基于最近
            {` ${formatNumber(data.summary.cohortSize)} `}
            条检验的关联数据。切片用于定位调查方向，不代表全量历史结论。
          </p>
        </Panel>

        <section className="grid gap-6 xl:grid-cols-[1.2fr_0.8fr]">
          <Panel className="space-y-5">
            <SectionTitle
              title="缺陷聚合"
              description="按缺陷代码与严重度聚合，优先展示数量最高的缺陷模式。"
              badge={`${formatNumber(data.summary.defectRecords)} 条缺陷记录`}
            />
            {data.defectCodes.length === 0 ? (
              <p className="text-sm text-ink/45">当前没有缺陷记录。</p>
            ) : (
              <div className="space-y-3">
                {data.defectCodes.map((row) => (
                  <div key={row.code}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <div>
                        <Link
                          href={`${basePath}/data/Defect?q=${encodeURIComponent(row.code)}`}
                          className="font-mono text-sm font-semibold text-ink hover:text-accent hover:underline"
                        >
                          {row.code}
                        </Link>
                        <span className="ml-2 text-sm text-ink/65">
                          {row.description || "—"}
                        </span>
                      </div>
                      <span className="font-mono text-xs text-ink/50">
                        {formatNumber(row.quantity)} 件 · {formatNumber(row.records)} 条 ·{" "}
                        {formatPercent(row.share)}
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-ink/5">
                      <div
                        className="h-2 rounded-full bg-accent"
                        style={{
                          width: `${Math.max(
                            4,
                            Math.round((row.quantity / maxDefectQuantity) * 100),
                          )}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel className="space-y-5">
            <SectionTitle
              title="检验结果与严重度"
              description="全量检验结果分布与缺陷严重度。"
            />
            <div className="grid grid-cols-3 gap-2">
              {RESULT_ORDER.map((result) => {
                const row = data.resultRows.find((item) => item.result === result);
                return (
                  <div
                    key={result}
                    className="rounded-xl border border-ink/10 bg-paper/60 p-3 text-center"
                  >
                    <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink/40">
                      {statusLabel(result)}
                    </p>
                    <p className={`mt-2 text-xl font-semibold ${resultToneClass(result)}`}>
                      {formatNumber(row?.count ?? 0)}
                    </p>
                    <p className="mt-1 text-[11px] text-ink/40">
                      不良率 {formatPercent(row?.defectRate ?? 0)}
                    </p>
                  </div>
                );
              })}
            </div>

            <div className="space-y-2">
              {data.severityRows.length === 0 ? (
                <p className="text-sm text-ink/45">当前没有严重度数据。</p>
              ) : (
                data.severityRows.map((row) => (
                  <div
                    key={row.severity}
                    className="flex items-center justify-between rounded-lg border border-ink/5 bg-white px-3 py-2 text-sm"
                  >
                    <span className="flex items-center gap-2">
                      <Badge tone={severityTone(row.severity)}>
                        {statusLabel(row.severity)}
                      </Badge>
                      <span className="text-xs text-ink/45">
                        {formatNumber(row.records)} 条记录
                      </span>
                    </span>
                    <span className="font-mono text-xs text-ink/60">
                      {formatNumber(row.quantity)} 件
                    </span>
                  </div>
                ))
              )}
            </div>
          </Panel>
        </section>

        <section className="grid gap-6 xl:grid-cols-2">
          <SlicePanel
            title="按设备切片"
            description="通过工单 → 生产报工关联设备；不良率显著高于基线的设备进入根因假设。"
            slices={data.machineSlices}
            emptyLabel="当前窗口没有可关联的设备。"
            basePath={basePath}
          />
          <SlicePanel
            title="按班次切片"
            description="通过生产报工操作员 → 班次关联；对比不同班次的缺陷集中度。"
            slices={data.shiftSlices}
            emptyLabel="当前窗口没有可关联的班次。"
            basePath={basePath}
          />
          <SlicePanel
            title="按批次切片"
            description="检验直接关联生产批次；优先关注不合格与缺陷数量高的批次。"
            slices={data.batchSlices}
            emptyLabel="当前窗口没有可关联的批次。"
            basePath={basePath}
          />
          <SlicePanel
            title="按资质切片"
            description="通过操作员 → 资质证书 → 技能关联；未认证或过期证书会单独标记。"
            slices={data.qualificationSlices}
            emptyLabel="当前窗口没有可关联的资质。"
            basePath={basePath}
          />
        </section>

        <Panel className="space-y-4">
          <SectionTitle
            title="根因假设"
            description="确定性规则基于调查窗口计算，不是模型结论；每条假设都附带证据与建议动作。"
            badge={`${data.hypotheses.length} 条`}
          />
          {data.hypotheses.length === 0 ? (
            <p className="rounded-xl border border-dashed border-ink/10 bg-paper/40 px-4 py-6 text-center text-sm text-ink/45">
              当前窗口未发现显著的设备、班次、资质、批次或缺陷模式聚集。
            </p>
          ) : (
            <div className="grid gap-3 lg:grid-cols-2">
              {data.hypotheses.map((hypothesis) => (
                <HypothesisCard
                  key={hypothesis.id}
                  hypothesis={hypothesis}
                  basePath={basePath}
                />
              ))}
            </div>
          )}
        </Panel>

        <section className="grid gap-6 xl:grid-cols-2">
          <ActionPanel
            title="隔离候选批次"
            description="来自不合格检验且仍可隔离的批次。动作会复用既有动作契约、审批、写回与审计链路。"
            candidates={data.quarantineCandidates}
            action={quarantineAction}
            actionLabel="隔离批次"
            emptyLabel="当前没有需要隔离的候选批次。"
            tenant={context.tenant.slug}
            project={context.project.slug}
            basePath={basePath}
            sharedTypes={sharedTypes}
          />
          <ActionPanel
            title="维修候选设备"
            description="来自设备切片中缺陷率最高的设备。维修动作会创建维护工单并进入既有动作执行链路。"
            candidates={data.maintenanceCandidates}
            action={maintenanceAction}
            actionLabel="安排维修"
            emptyLabel="当前没有需要维修的候选设备。"
            tenant={context.tenant.slug}
            project={context.project.slug}
            basePath={basePath}
            sharedTypes={sharedTypes}
          />
        </section>

        <Panel className="space-y-4">
          <SectionTitle
            title="最近非合格检验"
            description="最近窗口内的不合格与有条件通过检验，可下钻到检验、批次、工单、设备与资质对象。"
            badge={`${formatNumber(data.recentNonconforming.length)} 条展示`}
          />
          {data.recentNonconforming.length === 0 ? (
            <p className="text-sm text-ink/45">当前窗口没有非合格检验。</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1180px] text-left text-sm">
                <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
                  <tr>
                    <th className="py-2 pr-3 font-semibold">检验</th>
                    <th className="py-2 pr-3 font-semibold">结果</th>
                    <th className="py-2 pr-3 font-semibold">时间</th>
                    <th className="py-2 pr-3 font-semibold">批次</th>
                    <th className="py-2 pr-3 font-semibold">工单 / 设备</th>
                    <th className="py-2 pr-3 font-semibold">班次 / 资质</th>
                    <th className="py-2 pr-3 font-semibold">缺陷</th>
                    <th className="py-2 text-right font-semibold">数量</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-ink/5">
                  {data.recentNonconforming.map((row) => {
                    const result = text(row.inspection.data.result);
                    const codes = unique(
                      row.defects.map((defect) => text(defect.data.defectCode)),
                    );
                    return (
                      <tr key={row.inspection.id}>
                        <td className="py-3 pr-3">
                          <Link
                            href={objectHref(basePath, "QualityInspection", row.inspection.primaryKey)}
                            className="font-semibold text-ink hover:text-accent hover:underline"
                          >
                            {row.inspection.title || row.inspection.primaryKey}
                          </Link>
                          <p className="mt-0.5 font-mono text-[11px] text-ink/35">
                            {row.inspection.primaryKey}
                          </p>
                        </td>
                        <td className="py-3 pr-3">
                          <Badge tone={resultTone(result)}>{statusLabel(result)}</Badge>
                        </td>
                        <td className="py-3 pr-3 text-xs text-ink/55">
                          {formatWhen(text(row.inspection.data.inspectedAt), timezone)}
                        </td>
                        <td className="py-3 pr-3 text-xs">
                          {row.batch ? (
                            <ObjectLink
                              basePath={basePath}
                              objectType="Batch"
                              primaryKey={row.batch.primaryKey}
                              label={row.batch.title || row.batch.primaryKey}
                            />
                          ) : (
                            <span className="text-ink/35">—</span>
                          )}
                        </td>
                        <td className="py-3 pr-3 text-xs">
                          <div className="space-y-1">
                            {row.workOrder ? (
                              <ObjectLink
                                basePath={basePath}
                                objectType="WorkOrder"
                                primaryKey={row.workOrder.primaryKey}
                                label={row.workOrder.title || row.workOrder.primaryKey}
                              />
                            ) : (
                              <span className="text-ink/35">—</span>
                            )}
                            {row.machine ? (
                              <ObjectLink
                                basePath={basePath}
                                objectType="Machine"
                                primaryKey={row.machine.primaryKey}
                                label={row.machine.title || row.machine.primaryKey}
                              />
                            ) : (
                              <span className="text-ink/35">—</span>
                            )}
                          </div>
                        </td>
                        <td className="py-3 pr-3 text-xs">
                          <div className="space-y-1">
                            <span className="block text-ink/65">
                              {row.shift?.title ?? "未关联班次"}
                            </span>
                            <span className="block text-ink/45">
                              {row.qualificationLabel}
                              {row.qualificationDetail ? ` · ${row.qualificationDetail}` : ""}
                            </span>
                          </div>
                        </td>
                        <td className="py-3 pr-3 text-xs text-ink/60">
                          {codes.length > 0 ? codes.join("、") : "—"}
                        </td>
                        <td className="py-3 text-right font-mono text-xs text-ink/60">
                          {formatNumber(row.defectQuantity)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Quality Workbench · read-only investigation + guarded actions</span>
        <span>缺陷 → 设备 / 批次 / 班次 / 资质 · 根因假设 → 隔离 / 维修</span>
      </footer>

      <CopilotDock
        tenant={context.tenant.slug}
        project={context.project.slug}
        ontologyBase={basePath}
        actionsBase={basePath}
        suggestions={COPILOT_SUGGESTIONS}
        title="质量 Copilot"
      />
    </div>
  );
}

function QualityHeader({
  tenantName,
  projectName,
  tenantSlug,
  projectSlug,
  basePath,
  active,
  actions,
}: {
  tenantName: string;
  projectName: string;
  tenantSlug: string;
  projectSlug: string;
  basePath: string;
  active: "quality";
  actions?: ReactNode;
}) {
  return (
    <BusinessHeader
      tenantSlug={tenantSlug}
      projectSlug={projectSlug}
      tenantName={tenantName}
      projectName={projectName}
      basePath={basePath}
      appLabel="Quality Workbench"
      title="质量调查工作台"
      description="从缺陷聚合与严重度分析出发，按设备、批次、班次和资质切片，生成可解释的根因假设，并通过隔离批次与安排维修动作闭环。"
      active={active}
      badge={<LiveBadge label="QUALITY · DEMO" />}
      actions={actions}
    />
  );
}

function SectionTitle({
  title,
  description,
  badge,
}: {
  title: string;
  description: string;
  badge?: string;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div>
        <h2 className="text-base font-semibold text-ink">{title}</h2>
        <p className="mt-1 max-w-3xl text-xs leading-5 text-ink/45">{description}</p>
      </div>
      {badge ? <Badge>{badge}</Badge> : null}
    </div>
  );
}

function SlicePanel({
  title,
  description,
  slices,
  emptyLabel,
  basePath,
}: {
  title: string;
  description: string;
  slices: QualitySlice[];
  emptyLabel: string;
  basePath: string;
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle title={title} description={description} />
      {slices.length === 0 ? (
        <p className="text-sm text-ink/45">{emptyLabel}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                <th className="py-2 pr-3 font-semibold">切片</th>
                <th className="py-2 pr-3 text-right font-semibold">检验</th>
                <th className="py-2 pr-3 text-right font-semibold">缺陷</th>
                <th className="py-2 pr-3 text-right font-semibold">不良率</th>
                <th className="py-2 font-semibold">主要缺陷</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {slices.map((slice) => (
                <tr key={slice.key}>
                  <td className="py-2.5 pr-3">
                    <SliceLabel slice={slice} basePath={basePath} />
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(slice.inspections)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-xs text-ink/55">
                    {formatNumber(slice.defectQuantity)}
                  </td>
                  <td className="py-2.5 pr-3 text-right">
                    <span
                      className={`font-mono text-xs font-semibold ${
                        slice.defectRate > 0.03
                          ? "text-rose-600"
                          : slice.defectRate > 0.01
                            ? "text-amber-700"
                            : "text-emerald-700"
                      }`}
                    >
                      {formatPercent(slice.defectRate)}
                    </span>
                  </td>
                  <td className="py-2.5 text-xs text-ink/55">
                    {slice.topDefect
                      ? `${slice.topDefect.code} · ${formatNumber(
                          slice.topDefect.quantity,
                        )} 件`
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function SliceLabel({
  slice,
  basePath,
}: {
  slice: QualitySlice;
  basePath: string;
}) {
  const label = slice.ref ? (
    <Link
      href={objectHref(basePath, slice.ref.objectType, slice.ref.primaryKey)}
      className="font-semibold text-ink hover:text-accent hover:underline"
    >
      {slice.label}
    </Link>
  ) : (
    <span className="font-semibold text-ink">{slice.label}</span>
  );

  return (
    <div>
      {label}
      <p className="mt-0.5 max-w-[260px] truncate text-[11px] text-ink/40" title={slice.detail}>
        {slice.detail}
      </p>
    </div>
  );
}

function HypothesisCard({
  hypothesis,
  basePath,
}: {
  hypothesis: QualityHypothesis;
  basePath: string;
}) {
  const style = LEVEL_STYLES[hypothesis.level];
  return (
    <article
      className={`rounded-xl border border-l-4 border-ink/10 bg-white p-4 ${style.bar}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={style.tone}>{style.label}</Badge>
        <Badge>{hypothesisCategoryLabel(hypothesis.category)}</Badge>
        <h3 className="text-sm font-semibold text-ink">{hypothesis.title}</h3>
      </div>
      <p className="mt-2 text-xs leading-5 text-ink/60">{hypothesis.detail}</p>
      <ul className="mt-3 space-y-1 text-xs leading-5 text-ink/50">
        {hypothesis.evidence.map((item) => (
          <li key={item} className="flex gap-1.5">
            <span className="text-accent">·</span>
            <span>{item}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 rounded-lg bg-paper/70 px-3 py-2 text-xs leading-5 text-ink/60">
        <span className="font-semibold text-ink/70">建议动作：</span>
        {hypothesis.recommendation}
      </p>
      {hypothesis.ref ? (
        <Link
          href={objectHref(
            basePath,
            hypothesis.ref.objectType,
            hypothesis.ref.primaryKey,
          )}
          className="mt-3 inline-flex text-xs font-semibold text-accent hover:underline"
        >
          查看 {hypothesis.ref.title || hypothesis.ref.primaryKey} →
        </Link>
      ) : null}
    </article>
  );
}

function ActionPanel({
  title,
  description,
  candidates,
  action,
  actionLabel,
  emptyLabel,
  tenant,
  project,
  basePath,
  sharedTypes,
}: {
  title: string;
  description: string;
  candidates: QualityActionCandidate[];
  action: ActionTypeIndex | undefined;
  actionLabel: string;
  emptyLabel: string;
  tenant: string;
  project: string;
  basePath: string;
  sharedTypes: SharedPropertyType[];
}) {
  return (
    <Panel className="space-y-4">
      <SectionTitle
        title={title}
        description={description}
        badge={
          action
            ? `${candidates.length} 个候选 · ${actionLabel}`
            : "动作未发布"
        }
      />
      {candidates.length === 0 ? (
        <p className="text-sm text-ink/45">{emptyLabel}</p>
      ) : action ? (
        <div className="space-y-3">
          {candidates.map((candidate) => (
            <div key={`${candidate.target.objectType}:${candidate.target.primaryKey}`}>
              <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-ink/55">
                <Link
                  href={objectHref(
                    basePath,
                    candidate.target.objectType,
                    candidate.target.primaryKey,
                  )}
                  className="font-semibold text-ink hover:text-accent hover:underline"
                >
                  {candidate.title}
                </Link>
                <span>{candidate.detail}</span>
              </div>
              <ActionLauncher
                tenant={tenant}
                project={project}
                basePath={basePath}
                action={action}
                target={candidate.target}
                sharedTypes={sharedTypes}
              />
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-xl border border-dashed border-ink/10 bg-paper/40 px-4 py-5 text-sm text-ink/55">
          <p>当前已发布本体没有 {actionLabel} 动作。</p>
          <Link
            href={`${basePath}/actions`}
            className="mt-2 inline-flex text-xs font-semibold text-accent hover:underline"
          >
            查看动作目录 →
          </Link>
        </div>
      )}
    </Panel>
  );
}

function ObjectLink({
  basePath,
  objectType,
  primaryKey,
  label,
}: {
  basePath: string;
  objectType: string;
  primaryKey: string;
  label: string;
}) {
  return (
    <Link
      href={objectHref(basePath, objectType, primaryKey)}
      className="block text-ink/65 hover:text-accent hover:underline"
    >
      {label}
    </Link>
  );
}

function objectHref(basePath: string, objectType: string, primaryKey: string): string {
  return `${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(
    primaryKey,
  )}`;
}

function hypothesisCategoryLabel(category: QualityHypothesis["category"]): string {
  const labels: Record<QualityHypothesis["category"], string> = {
    machine: "设备",
    shift: "班次",
    qualification: "资质",
    batch: "批次",
    defect: "缺陷模式",
    data: "数据窗口",
  };
  return labels[category];
}

function severityTone(severity: string): Tone {
  if (severity === "critical") {
    return "danger";
  }
  if (severity === "major") {
    return "warning";
  }
  return "neutral";
}

function resultTone(result: string): Tone {
  if (result === "fail") {
    return "danger";
  }
  if (result === "conditional") {
    return "warning";
  }
  return "success";
}

function resultToneClass(result: string): string {
  if (result === "fail") {
    return "text-rose-600";
  }
  if (result === "conditional") {
    return "text-amber-700";
  }
  return "text-emerald-700";
}

function formatWhen(value: string, timeZone: string = "UTC"): string {
  if (!value) {
    return "—";
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return value;
  }
  return formatDateTime(value, timeZone);
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : value === null || value === undefined ? "" : String(value);
}

function unique(values: string[]): string[] {
  return [...new Set(values.filter((value) => value !== ""))];
}