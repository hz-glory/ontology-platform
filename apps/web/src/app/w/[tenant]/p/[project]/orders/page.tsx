import Link from "next/link";

import { BusinessHeader, LiveBadge } from "@/components/business/BusinessHeader";
import { CopilotDock } from "@/components/copilot/CopilotDock";
import { Badge, EmptyState, MetricCard, Panel } from "@/components/ontology/ui";
import type { Tone } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import {
  loadOrderList,
  statusLabel,
} from "@/lib/order-360";
import type { OrderListItem } from "@/lib/order-360";
import {
  controlTowerPath,
  getDevContext,
  loadPublishedObjectTypes,
  ontologyBasePath,
  order360Path,
  orderListPath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type OrderListPageProps = {
  params: Promise<{ tenant: string; project: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

const STATUS_ORDER = [
  "draft",
  "confirmed",
  "released",
  "in_production",
  "shipped",
  "closed",
  "cancelled",
];

const PAGE_SIZE = 20;

const COPILOT_SUGGESTIONS = [
  'call list_object_types {}，列出本体中的对象类型',
  'call query_objects {"objectType": "SalesOrder", "limit": 3}，总结这些订单的状态与金额',
];

export default async function OrderListPage({
  params,
  searchParams,
}: OrderListPageProps) {
  const { tenant, project } = await params;
  const sp = await searchParams;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const objectTypes = await loadPublishedObjectTypes(context.project.id);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const listPath = orderListPath(context.tenant.slug, context.project.slug);

  const query = firstValue(sp.q)?.trim() ?? "";
  const status = firstValue(sp.status)?.trim() ?? "";
  const page = clampInt(firstValue(sp.page), 1, 1, 10_000);
  const offset = (page - 1) * PAGE_SIZE;

  if (!objectTypes.some((objectType) => objectType.apiName === "SalesOrder")) {
    return (
      <div className="min-h-screen bg-paper">
        <BusinessHeader
          tenantSlug={context.tenant.slug}
          projectSlug={context.project.slug}
          tenantName={context.tenant.name}
          projectName={context.project.name}
          basePath={basePath}
          appLabel="Order 360"
          title="订单 360"
          description="从销售订单到客户、物料、BOM、库存、采购、生产工单与质量检验的跨系统视图。"
          active="orders"
          badge={<LiveBadge />}
        />
        <main className="mx-auto max-w-7xl px-6 py-10 md:px-8">
          <EmptyState
            title="当前本体没有销售订单"
            description="订单 360 需要已发布本体包含 SalesOrder 对象类型。请切换项目或先在设计器中发布销售订单模型。"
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

  const available = new Set(objectTypes.map((objectType) => objectType.apiName));
  const data = await loadOrderList(
    context.project.id,
    { query, status, limit: PAGE_SIZE, offset },
    available,
  );
  const statuses = [...data.statusCounts].sort(
    (left, right) =>
      statusIndex(left.status) - statusIndex(right.status) ||
      left.status.localeCompare(right.status),
  );
  const totalPages = Math.max(1, Math.ceil(data.ordersTotal / PAGE_SIZE));

  return (
    <div className="min-h-screen bg-paper">
      <BusinessHeader
        tenantSlug={context.tenant.slug}
        projectSlug={context.project.slug}
        tenantName={context.tenant.name}
        projectName={context.project.name}
        basePath={basePath}
        appLabel="Order 360"
        title="订单 360"
        description="以销售订单为主线，联动客户、产品 BOM、库存、采购、生产工单与质量检验。每个节点都能下钻到对象详情。"
        active="orders"
        badge={<LiveBadge />}
        actions={
          <>
            <Link
              href={controlTowerPath(context.tenant.slug, context.project.slug)}
              className="rounded-lg border border-white/15 bg-white/5 px-4 py-2 text-white/80 transition hover:bg-white/10"
            >
              运营控制塔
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
          </>
        }
      />

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-10 md:px-8">
        {data.warnings.length > 0 ? (
          <Panel className="border-amber-200 bg-amber-50/70">
            <p className="text-sm font-semibold text-amber-900">
              部分订单数据读取失败（{data.warnings.length}）
            </p>
            <ul className="mt-2 space-y-1 text-xs leading-5 text-amber-900/70">
              {data.warnings.slice(0, 4).map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </Panel>
        ) : null}

        <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="销售订单"
            value={formatNumber(data.totalOrders)}
            detail={`${data.inProduction} 个生产中 · ${data.shipped} 个已发货`}
            tone="accent"
          />
          <MetricCard
            label="逾期未交付"
            value={formatNumber(data.openOverdue)}
            detail="已确认/已下达/生产中，且需求日期已过"
            tone="danger"
          />
          <MetricCard
            label="已发货"
            value={formatNumber(data.shipped)}
            detail="已进入物流或客户交付阶段"
            tone="success"
          />
          <MetricCard
            label="已关闭"
            value={formatNumber(data.closed)}
            detail="历史已关闭订单"
          />
        </section>

        <Panel className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-ink">需要关注</h2>
              <p className="mt-1 text-xs leading-5 text-ink/45">
                按客户需求日期升序，优先展示逾期最久的未交付订单。
              </p>
            </div>
            <Badge tone={data.openOverdue > 0 ? "danger" : "success"}>
              {data.openOverdue > 0 ? `${formatNumber(data.openOverdue)} 个逾期` : "无逾期"}
            </Badge>
          </div>

          {data.attention.length === 0 ? (
            <p className="text-sm text-ink/45">当前没有逾期未交付订单。</p>
          ) : (
            <OrderTable
              items={data.attention}
              basePath={basePath}
              tenant={context.tenant.slug}
              project={context.project.slug}
             timeZone={timezone} />
          )}
        </Panel>

        <Panel className="space-y-5">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
            <div>
              <h2 className="text-base font-semibold text-ink">全部订单</h2>
              <p className="mt-1 text-xs leading-5 text-ink/45">
                共 {formatNumber(data.ordersTotal)} 条匹配记录，按订单日期倒序。
              </p>
            </div>

            <form method="get" className="flex flex-wrap items-end gap-2">
              <label className="flex flex-col gap-1 text-xs font-semibold text-ink/50">
                搜索
                <input
                  type="search"
                  name="q"
                  defaultValue={query}
                  placeholder="订单号 / 客户 ID"
                  className="w-48 rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm font-normal text-ink outline-none focus:border-accent"
                />
              </label>
              <label className="flex flex-col gap-1 text-xs font-semibold text-ink/50">
                状态
                <select
                  name="status"
                  defaultValue={status}
                  className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm font-normal text-ink outline-none focus:border-accent"
                >
                  <option value="">全部状态</option>
                  {statuses.map((row) => (
                    <option key={row.status} value={row.status}>
                      {statusLabel(row.status)}（{row.count}）
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="submit"
                className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white hover:bg-ink/90"
              >
                筛选
              </button>
              {query || status ? (
                <Link
                  href={listPath}
                  className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink hover:bg-ink/5"
                >
                  清除
                </Link>
              ) : null}
            </form>
          </div>

          {data.orders.length === 0 ? (
            <EmptyState
              title="没有匹配的订单"
              description="调整订单号搜索或状态筛选后重试。"
              action={
                <Link
                  href={listPath}
                  className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
                >
                  查看全部订单
                </Link>
              }
            />
          ) : (
            <>
              <OrderTable
                items={data.orders}
                basePath={basePath}
                tenant={context.tenant.slug}
                project={context.project.slug}
               timeZone={timezone} />
              <Pagination
                page={page}
                totalPages={totalPages}
                total={data.ordersTotal}
                listPath={listPath}
                query={query}
                status={status}
              />
            </>
          )}
        </Panel>
      </main>

      <footer className="mx-auto flex max-w-7xl flex-col gap-2 border-t border-ink/10 px-6 py-6 text-xs text-ink/45 md:flex-row md:justify-between md:px-8">
        <span>Order 360 · read-only demo view</span>
        <span>订单 → 生产 → 质量 → 采购 → 库存 · 全链路下钻</span>
      </footer>

      <CopilotDock
        tenant={context.tenant.slug}
        project={context.project.slug}
        ontologyBase={basePath}
        actionsBase={basePath}
        suggestions={COPILOT_SUGGESTIONS}
        title="订单 Copilot"
      />
    </div>
  );
}

function OrderTable({
  items,
  basePath,
  tenant,
  project,
  timeZone,
}: {
  items: OrderListItem[];
  basePath: string;
  tenant: string;
  project: string;
  timeZone: string;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[920px] text-left text-sm">
        <thead className="border-b border-ink/10 text-[11px] uppercase tracking-[0.12em] text-ink/40">
          <tr>
            <th className="py-2 pr-3 font-semibold">订单</th>
            <th className="py-2 pr-3 font-semibold">客户</th>
            <th className="py-2 pr-3 font-semibold">状态</th>
            <th className="py-2 pr-3 font-semibold">订单日期</th>
            <th className="py-2 pr-3 font-semibold">需求日期</th>
            <th className="py-2 pr-3 font-semibold">逾期</th>
            <th className="py-2 pr-3 text-right font-semibold">金额</th>
            <th className="py-2 text-right font-semibold">360</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-ink/5">
          {items.map((item) => {
            const order = item.order;
            const customerId = stringValue(order.data.customerId);
            return (
              <tr key={order.id}>
                <td className="py-3 pr-3">
                  <Link
                    href={order360Path(tenant, project, order.primaryKey)}
                    className="font-semibold text-ink hover:text-accent hover:underline"
                  >
                    {order.title || order.primaryKey}
                  </Link>
                  <p className="mt-0.5 font-mono text-[11px] text-ink/35">
                    {order.primaryKey}
                  </p>
                </td>
                <td className="py-3 pr-3">
                  {item.customer ? (
                    <Link
                      href={`${basePath}/data/Customer/${encodeURIComponent(
                        customerId || item.customer.primaryKey,
                      )}`}
                      className="text-ink/70 hover:text-accent hover:underline"
                    >
                      {item.customer.title}
                    </Link>
                  ) : (
                    <span className="font-mono text-xs text-ink/45">
                      {customerId || "—"}
                    </span>
                  )}
                </td>
                <td className="py-3 pr-3">
                  <StatusBadge value={stringValue(order.data.status)} />
                </td>
                <td className="py-3 pr-3 text-xs text-ink/55">
                  {formatDate(order.data.orderDate, timeZone)}
                </td>
                <td className="py-3 pr-3 text-xs text-ink/55">
                  {formatDate(order.data.requestedDate, timeZone)}
                </td>
                <td className="py-3 pr-3">
                  {item.overdueDays > 0 ? (
                    <Badge tone={item.overdueDays > 30 ? "danger" : "warning"}>
                      {item.overdueDays} 天
                    </Badge>
                  ) : (
                    <span className="text-xs text-ink/35">—</span>
                  )}
                </td>
                <td className="py-3 pr-3 text-right font-mono text-xs text-ink/60">
                  {formatMoney(order.data.totalAmount)}
                </td>
                <td className="py-3 text-right">
                  <Link
                    href={order360Path(tenant, project, order.primaryKey)}
                    className="rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
                  >
                    查看 →
                  </Link>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Pagination({
  page,
  totalPages,
  total,
  listPath,
  query,
  status,
}: {
  page: number;
  totalPages: number;
  total: number;
  listPath: string;
  query: string;
  status: string;
}) {
  const hrefFor = (target: number) => {
    const params = new URLSearchParams();
    if (query) {
      params.set("q", query);
    }
    if (status) {
      params.set("status", status);
    }
    if (target > 1) {
      params.set("page", String(target));
    }
    const suffix = params.toString();
    return suffix ? `${listPath}?${suffix}` : listPath;
  };

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-ink/5 pt-4 text-xs text-ink/50">
      <span>
        第 {page} / {totalPages} 页 · 共 {formatNumber(total)} 条
      </span>
      <div className="flex items-center gap-2">
        {page > 1 ? (
          <Link
            href={hrefFor(page - 1)}
            className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-semibold text-ink hover:bg-ink/5"
          >
            ← 上一页
          </Link>
        ) : (
          <span className="rounded-lg border border-ink/5 px-3 py-1.5 text-ink/25">
            ← 上一页
          </span>
        )}
        {page < totalPages ? (
          <Link
            href={hrefFor(page + 1)}
            className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-semibold text-ink hover:bg-ink/5"
          >
            下一页 →
          </Link>
        ) : (
          <span className="rounded-lg border border-ink/5 px-3 py-1.5 text-ink/25">
            下一页 →
          </span>
        )}
      </div>
    </div>
  );
}

function StatusBadge({ value }: { value: string }) {
  return <Badge tone={statusTone(value)}>{statusLabel(value)}</Badge>;
}

function statusTone(value: string): Tone {
  if (["cancelled", "fail", "faulted", "high", "blocked"].includes(value)) {
    return "danger";
  }
  if (
    ["paused", "conditional", "medium", "pending_approval", "maintenance", "constrained"].includes(
      value,
    )
  ) {
    return "warning";
  }
  if (
    ["completed", "closed", "pass", "received", "approved", "running", "active", "fulfilled"].includes(
      value,
    )
  ) {
    return "success";
  }
  if (["in_production", "in_progress", "released"].includes(value)) {
    return "accent";
  }
  return "neutral";
}

function formatDate(value: unknown, timeZone: string = "UTC"): string {
  const text = stringValue(value);
  if (!text) {
    return "—";
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    return text;
  }
  return formatDateTime(text, timeZone);
}

function formatMoney(value: unknown): string {
  if (!value || typeof value !== "object") {
    return "—";
  }
  const record = value as Record<string, unknown>;
  const amount =
    typeof record.amount === "number"
      ? record.amount
      : typeof record.amount === "string"
        ? Number(record.amount)
        : 0;
  const currency = typeof record.currency === "string" ? record.currency : "";
  return `${currency} ${amount.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`.trim();
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
}

function statusIndex(value: string): number {
  const index = STATUS_ORDER.indexOf(value);
  return index < 0 ? STATUS_ORDER.length : index;
}

function firstValue(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function clampInt(
  raw: string | undefined,
  fallback: number,
  min: number,
  max: number,
): number {
  const parsed = Number.parseInt(raw ?? "", 10);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(max, Math.max(min, parsed));
}

function stringValue(value: unknown): string {
  return typeof value === "string" ? value : value === null || value === undefined ? "" : String(value);
}