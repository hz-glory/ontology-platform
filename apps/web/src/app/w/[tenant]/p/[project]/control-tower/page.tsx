import Link from "next/link";
import type { ReactNode } from "react";

import { Badge, EmptyState, Panel } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";
import type {
  KpiValue,
  ObjectAggregateResponse,
  ObjectAggregateRow,
  ObjectEntry,
  ObjectListResponse,
} from "@/lib/api";
import {
  fetchKpis,
  fetchObjectAggregate,
  fetchObjectEntries,
  isApiError,
} from "@/lib/api";
import { formatDateTime, formatStatus } from "@/lib/format";
import {
  controlTowerPath,
  getDevContext,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ControlTowerPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

type Loaded<T> = {
  value: T;
  error: string | null;
};

const WORK_ORDER_STATUS_ORDER = [
  "in_progress",
  "released",
  "created",
  "paused",
  "completed",
  "cancelled",
];
const QUALITY_RESULT_ORDER = ["pass", "conditional", "fail"];
const RISK_ORDER = ["high", "medium", "low"];
const MACHINE_STATUS_ORDER = ["faulted", "maintenance", "running", "idle", "retired"];

const STATUS_LABELS: Record<string, string> = {
  created: "已创建",
  released: "已发布",
  in_progress: "生产中",
  paused: "已暂停",
  completed: "已完成",
  cancelled: "已取消",
  pass: "合格",
  conditional: "有条件通过",
  fail: "不合格",
  low: "低风险",
  medium: "中风险",
  high: "高风险",
  running: "运行",
  idle: "空闲",
  maintenance: "维护中",
  faulted: "故障",
  retired: "已退役",
};

const STATUS_COLORS: Record<string, string> = {
  in_progress: "bg-accent",
  released: "bg-sky-500",
  created: "bg-slate-400",
  paused: "bg-amber-500",
  completed: "bg-emerald-500",
  cancelled: "bg-rose-400",
  pass: "bg-emerald-500",
  conditional: "bg-amber-500",
  fail: "bg-rose-500",
  high: "bg-rose-500",
  medium: "bg-amber-500",
  low: "bg-emerald-500",
  faulted: "bg-rose-500",
  maintenance: "bg-sky-500",
  running: "bg-emerald-500",
  idle: "bg-slate-400",
  retired: "bg-slate-300",
};

export default async function ControlTowerPage({ params }: ControlTowerPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const projectId = context.project.id;
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const towerPath = controlTowerPath(context.tenant.slug, context.project.slug);
  const now = new Date().toISOString();

  const [
    kpis,
    workOrders,
    overdueWorkOrders,
    quality,
    failedInspections,
    suppliers,
    highRiskSuppliers,
    machines,
    lowInventory,
  ] = await Promise.all([
    load(fetchKpis(projectId), { kpis: [] }),
    load(
      fetchObjectAggregate(projectId, "WorkOrder", {
        groupBy: ["status"],
        metrics: [
          { function: "count", alias: "count" },
          { function: "sum", property: "plannedQuantity", alias: "planned" },
          { function: "sum", property: "completedQuantity", alias: "completed" },
          { function: "sum", property: "scrapQuantity", alias: "scrap" },
        ],
        limit: 20,
      }),
      emptyAggregate("WorkOrder"),
    ),
    load(
      fetchObjectEntries(projectId, "WorkOrder", {
        filters: [
          `plannedEnd:lt:${now}`,
          "status:neq:completed",
          "status:neq:cancelled",
        ],
        sorts: ["plannedEnd:asc"],
        limit: 6,
      }),
      emptyObjects(),
    ),
    load(
      fetchObjectAggregate(projectId, "QualityInspection", {
        groupBy: ["result"],
        metrics: [
          { function: "count", alias: "count" },
          { function: "sum", property: "defectCount", alias: "defects" },
          { function: "sum", property: "sampleSize", alias: "samples" },
        ],
        limit: 20,
      }),
      emptyAggregate("QualityInspection"),
    ),
    load(
      fetchObjectEntries(projectId, "QualityInspection", {
        filters: ["result:eq:fail"],
        sorts: ["inspectedAt:desc"],
        limit: 6,
      }),
      emptyObjects(),
    ),
    load(
      fetchObjectAggregate(projectId, "Supplier", {
        groupBy: ["riskTier"],
        metrics: [{ function: "count", alias: "count" }],
        limit: 20,
      }),
      emptyAggregate("Supplier"),
    ),
    load(
      fetchObjectEntries(projectId, "Supplier", {
        filters: ["riskTier:eq:high"],
        sorts: ["leadTimeDays:desc"],
        limit: 6,
      }),
      emptyObjects(),
    ),
    load(
      fetchObjectAggregate(projectId, "Machine", {
        groupBy: ["status"],
        metrics: [{ function: "count", alias: "count" }],
        limit: 20,
      }),
      emptyAggregate("Machine"),
    ),
    load(
      fetchObjectEntries(projectId, "InventoryBalance", {
        sorts: ["availableQuantity:asc"],
        limit: 6,
      }),
      emptyObjects(),
    ),
  ]);

  const errors = [
    kpis.error,
    workOrders.error,
    overdueWorkOrders.error,
    quality.error,
    failedInspections.error,
    suppliers.error,
    highRiskSuppliers.error,
    machines.error,
    lowInventory.error,
  ].filter((message): message is string => Boolean(message));

  return (
    <div className="min-h-screen bg-paper">
      <header className="border-b border-ink/10 bg-ink text-white">
        <div className="mx-auto max-w-7xl px-6 py-6 md:px-8">
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <Link href="/" className="font-semibold tracking-tight text-white">
              ODP Core
            </Link>
            <span className="text-white/20">/</span>
            <span className="text-white/55">Operations Control Tower</span>
            <span className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-emerald-300/30 bg-emerald-300/10 px-3 py-1 text-xs font-semibold text-emerald-200">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-300" />
              LIVE · DEMO
            </span>
          </div>

          <div className="mt-6 flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <p className="text-xs font-medium uppercase tracking-[0.22em] text-white/40">
                {context.tenant.name} / {context.project.name}
              </p>
              <h1 className="mt-2 text-3xl font-semibold tracking-tight md:text-4xl">
                运营控制塔
              </h1>
              <p className="mt-2 max-w-3xl text-sm leading-6 text-white/55">
                生产、质量、设备、供应商与库存的统一运营视图。每个数字都可下钻到对象详情，数据来自已发布本体与对象运行时。
              </p>
            </div>
            <div className="flex flex-wrap gap-2 text-xs font-semibold">
              <Link
                href={basePath}
                className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
              >
                本体管理
              </Link>
              <Link
                href={`${basePath}/kpis`}
                className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
              >
                指标口径
              </Link>
              <Link
                href={`${basePath}/data`}
                className="rounded-lg bg-white px-4 py-2 text-ink transition hover:bg-white/90"
              >
                对象数据 →
              </Link>
            </div>
          </div>

          <nav aria-label="业务应用导航" className="mt-6 flex gap-1 overflow-x-auto text-sm">
            <Link
              href={towerPath}
              aria-current="page"
              className="shrink-0 rounded-full bg-white px-4 py-2 font-semibold text-ink"
            >
              控制塔
            </Link>
            <Link
              href={`${basePath}/kpis`}
              className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
            >
              运营指标
            </Link>
            <Link
              href={`${basePath}/data/WorkOrder`}
              className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
            >
              生产工单
            </Link>
            <Link
              href={`${basePath}/data/QualityInspection`}
              className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
            >
              质量检验
            </Link>
            <Link
              href={`${basePath}/data/Supplier`}
              className="shrink-0 rounded-full px-4 py-2 font-medium text-white/60 transition hover:bg-white/10 hover:text-white"
            >
              供应商
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-10 md:px-8">
        {errors.length > 0 ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <p className="text-sm font-semibold text-amber-900">
              部分面板读取失败（{errors.length}）
            </p>
            <p className="mt-2 text-xs leading-5 text-amber-900/70">
              {errors.slice(0, 3).join(" · ")}
              {errors.length > 3 ? " · …" : ""}
            </p>
            <p className="mt-2 text-xs leading-5 text-amber-900/60">
              请确认 demo 数据已导入、本体已发布，且 API 服务可用。
            </p>
          </Panel>
        ) : null}

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
          {kpis.value.kpis.length === 0 ? (
            <div className="sm:col-span-2 xl:col-span-5">
              <EmptyState
                title="还没有运营指标"
                description="发布本体并导入制造业 demo 数据后，OTIF、OEE、缺陷率、库存可用率和供应商满足率会自动出现。"
              />
            </div>
          ) : (
            kpis.value.kpis.map((kpi) => (
              <KpiTile key={kpi.apiName} kpi={kpi} basePath={basePath} />
            ))
          )}
        </section>

        <section className="grid gap-6 lg:grid-cols-2">
          <WorkOrderPanel
            aggregate={workOrders.value}
            overdue={overdueWorkOrders.value}
            basePath={basePath}
          />
          <QualityPanel
            aggregate={quality.value}
            failed={failedInspections.value}
            basePath={basePath}
          />
          <SupplierPanel
            aggregate={suppliers.value}
            highRisk={highRiskSuppliers.value}
            basePath={basePath}
          />
          <MachinePanel aggregate={machines.value} basePath={basePath} />
        </section>

        <section className="grid gap-6 xl:grid-cols-3">
          <ObjectWatchList
            title="逾期生产工单"
            description="计划结束时间已过，且尚未完成或取消。"
            objects={overdueWorkOrders.value.items}
            basePath={basePath}
            empty="没有逾期工单。"
            columns={[
              {
                label: "工单",
                render: (item) => (
                  <ObjectLink object={item} basePath={basePath} label={item.title} />
                ),
              },
              { label: "状态", render: (item) => statusBadge(stringValue(item.data.status)) },
              {
                label: "计划结束",
                render: (item) => (
                  <span className="text-ink/55">{formatDateTime(stringValue(item.data.plannedEnd))}</span>
                ),
              },
              {
                label: "完成率",
                align: "right",
                render: (item) => completionLabel(item),
              },
            ]}
          />
          <ObjectWatchList
            title="不合格质量检验"
            description="最近判定为 fail 的检验记录。"
            objects={failedInspections.value.items}
            basePath={basePath}
            empty="没有不合格检验。"
            columns={[
              {
                label: "检验",
                render: (item) => (
                  <ObjectLink object={item} basePath={basePath} label={item.title} />
                ),
              },
              { label: "结果", render: (item) => statusBadge(stringValue(item.data.result)) },
              {
                label: "不良 / 样本",
                align: "right",
                render: (item) => (
                  <span className="font-mono text-xs text-ink/60">
                    {numberValue(item.data.defectCount)} / {numberValue(item.data.sampleSize)}
                  </span>
                ),
              },
              {
                label: "检验时间",
                render: (item) => (
                  <span className="text-ink/55">{formatDateTime(stringValue(item.data.inspectedAt))}</span>
                ),
              },
            ]}
          />
          <ObjectWatchList
            title="低库存预警"
            description="按可用数量升序，优先关注零库存与低库存物料。"
            objects={lowInventory.value.items}
            basePath={basePath}
            empty="没有库存记录。"
            columns={[
              {
                label: "库存",
                render: (item) => (
                  <ObjectLink object={item} basePath={basePath} label={item.title} />
                ),
              },
              {
                label: "物料",
                render: (item) => (
                  <span className="font-mono text-xs text-ink/60">
                    {stringValue(item.data.materialId) || "—"}
                  </span>
                ),
              },
              {
                label: "仓库",
                render: (item) => (
                  <span className="font-mono text-xs text-ink/50">
                    {stringValue(item.data.warehouseId) || "—"}
                  </span>
                ),
              },
              {
                label: "可用量",
                align: "right",
                render: (item) => {
                  const available = numberValue(item.data.availableQuantity);
                  return (
                    <span
                      className={`font-mono text-sm font-semibold ${
                        available <= 0 ? "text-rose-600" : "text-ink"
                      }`}
                    >
                      {formatNumber(available)}
                    </span>
                  );
                },
              },
            ]}
          />
        </section>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Operations Control Tower · read-only demo view</span>
        <span>数据来自已发布本体 · 下钻链接进入对象详情</span>
      </footer>
    </div>
  );
}

function WorkOrderPanel({
  aggregate,
  overdue,
  basePath,
}: {
  aggregate: ObjectAggregateResponse;
  overdue: ObjectListResponse;
  basePath: string;
}) {
  const rows = sortRows(aggregate.rows, WORK_ORDER_STATUS_ORDER);
  const total = rows.reduce((sum, row) => sum + metric(row, "count"), 0);
  const planned = rows.reduce((sum, row) => sum + metric(row, "planned"), 0);
  const completed = rows.reduce((sum, row) => sum + metric(row, "completed"), 0);
  const scrap = rows.reduce((sum, row) => sum + metric(row, "scrap"), 0);
  const completion = planned > 0 ? (completed / planned) * 100 : 0;

  return (
    <Panel className="space-y-5">
      <PanelHeader
        title="生产工单"
        description="按状态分布，汇总计划、完成与报废数量。"
        href={`${basePath}/data/WorkOrder`}
        badge={
          overdue.total > 0 ? (
            <Badge tone="danger">{overdue.total} 个逾期</Badge>
          ) : (
            <Badge tone="success">无逾期</Badge>
          )
        }
      />

      <div className="grid grid-cols-3 gap-3">
        <MiniStat label="工单总数" value={formatNumber(total)} />
        <MiniStat label="完成率" value={`${completion.toFixed(1)}%`} tone="success" />
        <MiniStat label="报废数量" value={formatNumber(scrap)} tone="warning" />
      </div>

      {rows.length === 0 ? (
        <p className="text-sm text-ink/45">还没有生产工单数据。</p>
      ) : (
        <div className="space-y-3">
          {rows.map((row) => {
            const status = groupValue(row, "status");
            const count = metric(row, "count");
            return (
              <DistributionRow
                key={status}
                label={statusLabel(status)}
                count={count}
                total={total}
                color={STATUS_COLORS[status] ?? "bg-slate-400"}
              />
            );
          })}
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 rounded-xl border border-ink/5 bg-ink/[0.02] p-4 text-xs">
        <span className="text-ink/50">
          计划数量 <span className="ml-1 font-mono font-semibold text-ink">{formatNumber(planned)}</span>
        </span>
        <span className="text-right text-ink/50">
          完成数量 <span className="ml-1 font-mono font-semibold text-ink">{formatNumber(completed)}</span>
        </span>
      </div>
    </Panel>
  );
}

function QualityPanel({
  aggregate,
  failed,
  basePath,
}: {
  aggregate: ObjectAggregateResponse;
  failed: ObjectListResponse;
  basePath: string;
}) {
  const rows = sortRows(aggregate.rows, QUALITY_RESULT_ORDER);
  const total = rows.reduce((sum, row) => sum + metric(row, "count"), 0);
  const defects = rows.reduce((sum, row) => sum + metric(row, "defects"), 0);
  const samples = rows.reduce((sum, row) => sum + metric(row, "samples"), 0);
  const defectRate = samples > 0 ? (defects / samples) * 100 : 0;
  const failedCount = metric(rows.find((row) => groupValue(row, "result") === "fail"), "count");

  return (
    <Panel className="space-y-5">
      <PanelHeader
        title="质量检验"
        description="检验结果分布与最近不合格记录。"
        href={`${basePath}/data/QualityInspection`}
        badge={
          failedCount > 0 ? (
            <Badge tone="danger">{failedCount} 条不合格</Badge>
          ) : (
            <Badge tone="success">全部合格</Badge>
          )
        }
      />

      <div className="grid grid-cols-3 gap-3">
        <MiniStat label="检验总数" value={formatNumber(total)} />
        <MiniStat
          label="综合不良率"
          value={`${defectRate.toFixed(1)}%`}
          tone={defectRate > 5 ? "danger" : "success"}
        />
        <MiniStat label="样本总量" value={formatNumber(samples)} />
      </div>

      {rows.length === 0 ? (
        <p className="text-sm text-ink/45">还没有质量检验数据。</p>
      ) : (
        <div className="space-y-3">
          {rows.map((row) => {
            const result = groupValue(row, "result");
            const count = metric(row, "count");
            return (
              <DistributionRow
                key={result}
                label={statusLabel(result)}
                count={count}
                total={total}
                color={STATUS_COLORS[result] ?? "bg-slate-400"}
              />
            );
          })}
        </div>
      )}

      <div>
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/40">
          最近不合格
        </p>
        {failed.items.length === 0 ? (
          <p className="mt-2 text-xs text-ink/45">暂无不合格检验。</p>
        ) : (
          <ul className="mt-2 divide-y divide-ink/5">
            {failed.items.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <ObjectLink object={item} basePath={basePath} label={item.title} />
                <span className="shrink-0 font-mono text-xs text-ink/50">
                  {numberValue(item.data.defectCount)} / {numberValue(item.data.sampleSize)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

function SupplierPanel({
  aggregate,
  highRisk,
  basePath,
}: {
  aggregate: ObjectAggregateResponse;
  highRisk: ObjectListResponse;
  basePath: string;
}) {
  const rows = sortRows(aggregate.rows, RISK_ORDER);
  const total = rows.reduce((sum, row) => sum + metric(row, "count"), 0);

  return (
    <Panel className="space-y-5">
      <PanelHeader
        title="供应商风险"
        description="按风险等级分布，重点关注高风险的交付周期。"
        href={`${basePath}/data/Supplier`}
        badge={
          highRisk.total > 0 ? (
            <Badge tone="warning">{highRisk.total} 家高风险</Badge>
          ) : (
            <Badge tone="success">风险可控</Badge>
          )
        }
      />

      {rows.length === 0 ? (
        <p className="text-sm text-ink/45">还没有供应商数据。</p>
      ) : (
        <div className="space-y-3">
          {rows.map((row) => {
            const risk = groupValue(row, "riskTier");
            const count = metric(row, "count");
            return (
              <DistributionRow
                key={risk}
                label={statusLabel(risk)}
                count={count}
                total={total}
                color={STATUS_COLORS[risk] ?? "bg-slate-400"}
              />
            );
          })}
        </div>
      )}

      <div>
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/40">
          高风险供应商
        </p>
        {highRisk.items.length === 0 ? (
          <p className="mt-2 text-xs text-ink/45">暂无高风险供应商。</p>
        ) : (
          <ul className="mt-2 divide-y divide-ink/5">
            {highRisk.items.map((item) => (
              <li key={item.id} className="flex items-center justify-between gap-3 py-2">
                <ObjectLink object={item} basePath={basePath} label={item.title} />
                <span className="shrink-0 text-xs text-ink/50">
                  交期 {numberValue(item.data.leadTimeDays)} 天
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Panel>
  );
}

function MachinePanel({
  aggregate,
  basePath,
}: {
  aggregate: ObjectAggregateResponse;
  basePath: string;
}) {
  const rows = sortRows(aggregate.rows, MACHINE_STATUS_ORDER);
  const total = rows.reduce((sum, row) => sum + metric(row, "count"), 0);
  const faulted = metric(
    rows.find((row) => groupValue(row, "status") === "faulted"),
    "count",
  );

  return (
    <Panel className="space-y-5">
      <PanelHeader
        title="设备状态"
        description="设备运行、维护与故障分布。"
        href={`${basePath}/data/Machine`}
        badge={
          faulted > 0 ? (
            <Badge tone="danger">{faulted} 台故障</Badge>
          ) : (
            <Badge tone="success">无故障</Badge>
          )
        }
      />

      {rows.length === 0 ? (
        <p className="text-sm text-ink/45">还没有设备数据。</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            {rows.map((row) => {
              const status = groupValue(row, "status");
              const count = metric(row, "count");
              return (
                <div
                  key={status}
                  className="rounded-xl border border-ink/5 bg-ink/[0.02] px-3 py-3"
                >
                  <span className="flex items-center gap-2 text-xs text-ink/50">
                    <span
                      className={`h-2 w-2 rounded-full ${STATUS_COLORS[status] ?? "bg-slate-400"}`}
                    />
                    {statusLabel(status)}
                  </span>
                  <p className="mt-2 text-xl font-semibold tracking-tight text-ink">
                    {formatNumber(count)}
                  </p>
                </div>
              );
            })}
          </div>
          <p className="text-xs text-ink/45">
            共 {formatNumber(total)} 台设备 ·{" "}
            <Link href={`${basePath}/data/Machine`} className="text-accent hover:underline">
              查看设备清单 →
            </Link>
          </p>
        </>
      )}
    </Panel>
  );
}

function ObjectWatchList({
  title,
  description,
  objects,
  basePath,
  empty,
  columns,
}: {
  title: string;
  description: string;
  objects: ObjectEntry[];
  basePath: string;
  empty: string;
  columns: WatchListColumn[];
}) {
  return (
    <Panel className="space-y-4">
      <div>
        <h3 className="text-base font-semibold text-ink">{title}</h3>
        <p className="mt-1 text-xs leading-5 text-ink/45">{description}</p>
      </div>
      {objects.length === 0 ? (
        <p className="text-sm text-ink/45">{empty}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] text-left text-sm">
            <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
              <tr>
                {columns.map((column) => (
                  <th
                    key={column.label}
                    className={`py-2 pr-3 font-semibold last:pr-0 ${
                      column.align === "right" ? "text-right" : ""
                    }`}
                  >
                    {column.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ink/5">
              {objects.map((item) => (
                <tr key={item.id}>
                  {columns.map((column) => (
                    <td
                      key={column.label}
                      className={`py-3 pr-3 last:pr-0 ${
                        column.align === "right" ? "text-right" : ""
                      }`}
                    >
                      {column.render(item)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

type WatchListColumn = {
  label: string;
  align?: "right";
  render: (item: ObjectEntry) => ReactNode;
};

function PanelHeader({
  title,
  description,
  href,
  badge,
}: {
  title: string;
  description: string;
  href: string;
  badge?: ReactNode;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-base font-semibold text-ink">{title}</h3>
          {badge}
        </div>
        <p className="mt-1 text-xs leading-5 text-ink/45">{description}</p>
      </div>
      <Link href={href} className="shrink-0 text-xs font-semibold text-accent hover:underline">
        对象列表 →
      </Link>
    </div>
  );
}

function MiniStat({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: string;
  tone?: "neutral" | "success" | "warning" | "danger";
}) {
  const color =
    tone === "success"
      ? "text-emerald-700"
      : tone === "warning"
        ? "text-amber-700"
        : tone === "danger"
          ? "text-rose-600"
          : "text-ink";
  return (
    <div className="rounded-xl border border-ink/5 bg-ink/[0.02] px-3 py-3">
      <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-ink/40">{label}</p>
      <p className={`mt-1.5 text-xl font-semibold tracking-tight ${color}`}>{value}</p>
    </div>
  );
}

function DistributionRow({
  label,
  count,
  total,
  color,
}: {
  label: string;
  count: number;
  total: number;
  color: string;
}) {
  const percent = total > 0 ? (count / total) * 100 : 0;
  return (
    <div>
      <div className="flex items-center justify-between gap-3 text-xs">
        <span className="text-ink/60">{label}</span>
        <span className="font-mono text-ink/50">
          {formatNumber(count)} · {percent.toFixed(1)}%
        </span>
      </div>
      <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-ink/[0.06]">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

function KpiTile({ kpi, basePath }: { kpi: KpiValue; basePath: string }) {
  const tone: Tone =
    kpi.status === "on_target"
      ? "success"
      : kpi.status === "off_target"
        ? "warning"
        : "neutral";
  const valueTone =
    kpi.status === "on_target"
      ? "text-emerald-700"
      : kpi.status === "off_target"
        ? "text-amber-700"
        : "text-ink/45";
  const source = kpi.objectTypes[0];
  const percent = Math.min(100, Math.max(0, (kpi.value ?? 0) * 100));

  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-semibold text-ink">{kpi.displayName}</p>
        <Badge tone={tone}>{kpiStatusLabel(kpi.status)}</Badge>
      </div>
      <p className={`mt-3 text-3xl font-semibold tracking-tight ${valueTone}`}>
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
      <div className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink/45">
        <span>{formatKpiTarget(kpi)}</span>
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
      {kpi.reason ? <p className="mt-2 text-[11px] text-ink/40">{kpi.reason}</p> : null}
    </div>
  );
}

function ObjectLink({
  object,
  basePath,
  label,
}: {
  object: ObjectEntry;
  basePath: string;
  label: string;
}) {
  return (
    <Link
      href={`${basePath}/data/${encodeURIComponent(object.objectType)}/${encodeURIComponent(
        object.primaryKey,
      )}`}
      className="font-medium text-ink hover:text-accent hover:underline"
    >
      {label || object.primaryKey}
    </Link>
  );
}

function statusBadge(value: string): ReactNode {
  const tone: Tone =
    value === "fail" || value === "faulted" || value === "high" || value === "cancelled"
      ? "danger"
      : value === "paused" || value === "conditional" || value === "medium"
        ? "warning"
        : value === "completed" || value === "pass" || value === "low" || value === "running"
          ? "success"
          : "neutral";
  return <Badge tone={tone}>{statusLabel(value)}</Badge>;
}

async function load<T>(promise: Promise<T>, fallback: T): Promise<Loaded<T>> {
  try {
    return { value: await promise, error: null };
  } catch (caught) {
    return {
      value: fallback,
      error: isApiError(caught)
        ? `${caught.code}: ${caught.message}`
        : caught instanceof Error
          ? caught.message
          : "读取失败",
    };
  }
}

function emptyAggregate(objectType: string): ObjectAggregateResponse {
  return {
    objectType,
    total: 0,
    groupBy: [],
    metrics: [],
    rows: [],
    limit: 0,
    offset: 0,
  };
}

function emptyObjects(): ObjectListResponse {
  return { items: [], total: 0, limit: 0, offset: 0 };
}

function sortRows(rows: ObjectAggregateRow[], order: string[]): ObjectAggregateRow[] {
  const index = new Map(order.map((value, position) => [value, position]));
  return [...rows].sort((left, right) => {
    const leftKey = Object.values(left.group)[0];
    const rightKey = Object.values(right.group)[0];
    const leftIndex = index.get(String(leftKey)) ?? order.length;
    const rightIndex = index.get(String(rightKey)) ?? order.length;
    return leftIndex - rightIndex;
  });
}

function groupValue(row: ObjectAggregateRow, key: string): string {
  const value = row.group[key];
  if (value === null || value === undefined) {
    return "—";
  }
  return String(value);
}

function metric(row: ObjectAggregateRow | undefined, alias: string): number {
  if (!row) {
    return 0;
  }
  const value = row.metrics[alias];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : value === null || value === undefined ? "" : String(value);
}

function numberValue(value: unknown): number {
  if (typeof value === "number" && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  }
  return 0;
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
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

function formatKpiTarget(kpi: KpiValue): string {
  if (kpi.target === null) {
    return "无目标";
  }
  const target =
    kpi.unit === "percent"
      ? `${(kpi.target * 100).toFixed(kpi.target * 100 < 10 ? 1 : 0)}%`
      : kpi.target.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  return kpi.direction === "lower" ? `目标 ≤ ${target}` : `目标 ≥ ${target}`;
}

function kpiStatusLabel(status: string): string {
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

function statusLabel(value: string): string {
  return STATUS_LABELS[value] ?? formatStatus(value);
}

function completionLabel(item: ObjectEntry): ReactNode {
  const derived = numberValue(item.data.completionRate);
  const planned = numberValue(item.data.plannedQuantity);
  const completed = numberValue(item.data.completedQuantity);
  const rate = derived > 0 ? derived : planned > 0 ? (completed / planned) * 100 : 0;
  return (
    <span className="font-mono text-xs text-ink/60">
      {rate > 1 ? rate.toFixed(1) : `${(rate * 100).toFixed(1)}`}%
    </span>
  );
}
