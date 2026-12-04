"use client";

import { useState } from "react";
import Link from "next/link";

import { IncidentStepButton } from "@/components/ontology/quality/IncidentStepButton";
import { Badge, Panel } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import type { ActionTypeIndex, FulfillmentRiskInvestigation, ObjectEntry } from "@/lib/api";

type Props = {
  tenant: string;
  project: string;
  basePath: string;
  salesOrder: string;
  investigation: FulfillmentRiskInvestigation;
  risks: ObjectEntry[];
  actionTypes: ActionTypeIndex[];
  timezone: string;
};

function ref(object: ObjectEntry | null) {
  if (!object) return null;
  return {
    objectType: object.objectType,
    primaryKey: object.primaryKey,
    title: object.title,
    revision: object.revision,
  };
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function FulfillmentRiskBoard({
  tenant,
  project,
  basePath,
  salesOrder,
  investigation,
  risks,
  actionTypes,
  timezone,
}: Props) {
  const [selected, setSelected] = useState(salesOrder);
  const risk = investigation.risk;
  const order = investigation.salesOrder;
  const production = investigation.productionOrders[0] ?? null;
  const fulfillment = investigation.fulfillment;
  const delay = typeof fulfillment?.delayDays === "number" ? fulfillment.delayDays : 0;
  const riskLevel = delay >= 30 ? "critical" : delay >= 14 ? "high" : "medium";
  const riskScore = Math.min(0.99, Math.max(0.05, delay / 60));
  const owner = text(order?.data?.salesRepId) || "EMP-00257";
  const rootCause = "生产与质量环节延迟，承诺日期存在违约风险";

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">履约闭环状态</h3>
            <p className="mt-1 text-xs text-ink/45">
              订单 {salesOrder} · 客户 {investigation.customer?.primaryKey ?? "—"} · 下游工单 {investigation.workOrders.length} · 批次 {investigation.batches.length}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={investigation.closurePct === 100 ? "success" : "warning"}>
              {investigation.closurePct}% 闭环
            </Badge>
            {risk ? <Badge tone="accent">{text(risk.data.status)}</Badge> : null}
          </div>
        </div>
        <ol className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
          {investigation.checklist.map((item) => (
            <li
              key={item.step}
              className={`rounded-xl border px-3 py-2 text-xs ${
                item.done
                  ? "border-emerald-200 bg-emerald-50/70 text-emerald-800"
                  : "border-ink/10 bg-paper/40 text-ink/50"
              }`}
            >
              <span className="mr-2">{item.done ? "✓" : "○"}</span>
              {item.label}
            </li>
          ))}
        </ol>
      </Panel>

      <Panel>
        <h3 className="text-base font-semibold">选择客户订单</h3>
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const next = new FormData(event.currentTarget).get("salesOrder");
            if (typeof next === "string" && next.trim()) {
              setSelected(next.trim());
              window.location.href = `${basePath}/orders/fulfillment?salesOrder=${encodeURIComponent(next.trim())}`;
            }
          }}
        >
          <input
            name="salesOrder"
            defaultValue={selected}
            placeholder="SO-01992"
            className="rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
          <button type="submit" className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white">
            调查
          </button>
        </form>
        {risks.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {risks.map((item) => (
              <a
                key={item.id}
                href={`${basePath}/orders/fulfillment?salesOrder=${encodeURIComponent(text(item.data.salesOrderId))}`}
                className="rounded-full border border-ink/10 px-2.5 py-1 text-[11px] text-ink/60 hover:bg-ink/5"
              >
                {item.title}
              </a>
            ))}
          </div>
        ) : null}
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[1.1fr_0.9fr]">
        <Panel>
          <h3 className="text-base font-semibold">履约证据链</h3>
          <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
            {([
              ["生产订单", fulfillment?.productionOrderCount ?? 0],
              ["生产工单", fulfillment?.workOrderCount ?? 0],
              ["批次", fulfillment?.batchCount ?? 0],
              ["缺陷", fulfillment?.defectCount ?? 0],
            ] as Array<[string, unknown]>).map(([label, value]) => (
              <div key={String(label)} className="rounded-lg border border-ink/10 bg-paper/40 p-2">
                <p className="text-ink/40">{label}</p>
                <p className="mt-1 text-sm font-semibold">{String(value)}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 space-y-2">
            {([
              ["销售订单", order],
              ["客户", investigation.customer],
              ["生产订单", production],
              ["履约风险", risk],
            ] as Array<[string, ObjectEntry | null]>).map(([label, object]) => (
              <div key={label} className="flex flex-wrap items-center gap-2 rounded-xl border border-ink/10 p-2">
                <span className="w-20 text-[11px] font-semibold text-ink/50">{label}</span>
                {object ? (
                  <Link
                    href={`${basePath}/data/${encodeURIComponent(object.objectType)}/${encodeURIComponent(object.primaryKey)}`}
                    className="text-xs font-medium text-accent hover:underline"
                  >
                    {object.title}
                  </Link>
                ) : (
                  <span className="text-xs text-ink/35">—</span>
                )}
              </div>
            ))}
          </div>
          <p className="mt-4 text-[11px] leading-5 text-ink/50">
            统计来自已发布的 <code className="font-mono">GetSalesOrderFulfillment</code> 本体查询；时间线与对象引用来自同一套已发布本体。
          </p>
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">闭环动作</h3>
          <p className="mt-1 text-xs text-ink/45">每个动作都走预览 → 审批 → 执行 → 审计 → outbox 副作用。</p>
          <div className="mt-4 space-y-3">
            <div>
              <p className="mb-1 text-xs font-semibold">1 · 履约风险识别</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="DetectFulfillmentRisk"
                label={risk ? "已识别" : "生成风险信号"}
                disabled={!order || Boolean(risk)}
                parameters={{
                  salesOrder: ref(order),
                  customerId: investigation.customer?.primaryKey ?? "",
                  promisedDate: text(order?.data?.requestedDate) || "2026-12-01",
                  projectedDate: "2026-12-20",
                  delayDays: delay || 15,
                  riskLevel,
                  riskScore,
                  rootCause,
                  ownerId: owner,
                  impactAmount: order?.data?.totalAmount ?? null,
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">2 · 生产加急（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="ExpediteProductionOrder"
                label="发起加急"
                disabled={!risk || !production}
                parameters={{
                  productionOrder: ref(production),
                  riskId: risk?.primaryKey ?? "",
                  newEnd: "2026-12-10T00:00:00Z",
                  reason: "客户承诺日期存在违约风险，申请提前完成生产",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">3 · 客户承诺更新</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="ConfirmPromiseToCustomer"
                label="确认承诺"
                disabled={!risk || !["detected", "assessing"].includes(text(risk.data.status))}
                parameters={{
                  risk: ref(risk),
                  newPromiseDate: "2026-12-18",
                  message: "生产已加急，新承诺交付日期 2026-12-18",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">4 · 风险关闭</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="CloseFulfillmentRisk"
                label="关闭风险"
                disabled={!risk || text(risk.data.status) === "closed"}
                parameters={{
                  risk: ref(risk),
                  rootCause,
                  responseNotes: "生产加急与客户承诺更新已完成，风险关闭。",
                }}
              />
            </div>
          </div>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <h3 className="text-base font-semibold">履约时间线</h3>
          {investigation.timeline.length === 0 ? (
            <p className="mt-3 text-xs text-ink/45">暂无关联事件。</p>
          ) : (
            <ol className="mt-3 space-y-2">
              {investigation.timeline.slice(0, 12).map((item, index) => (
                <li key={index} className="rounded-xl border border-ink/10 bg-paper/40 px-3 py-2 text-xs">
                  <span className="font-semibold">{String(item.linkType ?? item.eventType ?? "事件")}</span>
                  <span className="ml-2 text-ink/50">{String(item.title ?? item.primaryKey ?? "")}</span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
        <Panel>
          <h3 className="text-base font-semibold">执行与审计</h3>
          {investigation.actions.length === 0 ? (
            <p className="mt-3 text-xs text-ink/45">尚未发起履约响应动作。</p>
          ) : (
            <ul className="mt-3 space-y-1">
              {investigation.actions.slice(0, 8).map((item) => (
                <li key={String(item.id)} className="text-[11px] text-ink/55">
                  {String(item.actionType)} · {String(item.status)}
                </li>
              ))}
            </ul>
          )}
          {investigation.audits.length > 0 ? (
            <p className="mt-3 text-[11px] text-ink/40">
              最近审计：{text(investigation.audits[0].eventType)} ·{" "}
              {formatDateTime(text(investigation.audits[0].createdAt), timezone)}
            </p>
          ) : null}
        </Panel>
      </div>
    </div>
  );
}
