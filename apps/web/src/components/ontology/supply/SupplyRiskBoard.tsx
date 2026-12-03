"use client";

import { useState } from "react";
import Link from "next/link";

import { IncidentStepButton } from "@/components/ontology/quality/IncidentStepButton";
import { Badge, Panel } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import type { ActionTypeIndex, ObjectEntry, SupplyRiskInvestigation } from "@/lib/api";

type Props = {
  tenant: string;
  project: string;
  basePath: string;
  purchaseOrder: string;
  investigation: SupplyRiskInvestigation;
  incidents: ObjectEntry[];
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

function number(value: unknown): number {
  return typeof value === "number" ? value : 0;
}

export function SupplyRiskBoard({
  tenant,
  project,
  basePath,
  purchaseOrder,
  investigation,
  incidents,
  actionTypes,
  timezone,
}: Props) {
  const [selected, setSelected] = useState(purchaseOrder);
  const incident = investigation.incident;
  const order = investigation.purchaseOrder;
  const supplier = investigation.supplier;
  const scorecard = investigation.scorecard;
  const material = investigation.materials[0] ?? null;
  const delay = investigation.delayDays;
  const severity = delay >= 60 ? "critical" : delay >= 30 ? "high" : delay >= 14 ? "medium" : "low";
  const owner = text(order?.data?.buyerId) || "EMP-00288";
  const rootCause = text(scorecard?.rootCause) || `供应商交付延迟 ${delay} 天`;

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">风险闭环状态</h3>
            <p className="mt-1 text-xs text-ink/45">
              采购单 {purchaseOrder} · 供应商 {supplier?.primaryKey ?? "—"} · 延迟 {delay} 天
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge tone={investigation.closurePct === 100 ? "success" : "warning"}>
              {investigation.closurePct}% 闭环
            </Badge>
            {incident ? (
              <Badge tone={text(incident.data.status) === "closed" ? "success" : "accent"}>
                {text(incident.data.status)}
              </Badge>
            ) : null}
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
        <h3 className="text-base font-semibold">选择采购订单</h3>
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const next = new FormData(event.currentTarget).get("purchaseOrder");
            if (typeof next === "string" && next.trim()) {
              setSelected(next.trim());
              window.location.href = `${basePath}/supply-risk/incidents?purchaseOrder=${encodeURIComponent(next.trim())}`;
            }
          }}
        >
          <input
            name="purchaseOrder"
            defaultValue={selected}
            placeholder="PO-00005"
            className="rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            调查
          </button>
        </form>
        {incidents.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {incidents.map((item) => (
              <a
                key={item.id}
                href={`${basePath}/supply-risk/incidents?purchaseOrder=${encodeURIComponent(text(item.data.purchaseOrderId))}`}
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
          <h3 className="text-base font-semibold">影响链与证据</h3>
          <div className="mt-3 space-y-2">
            {([
              ["采购单", order],
              ["供应商", supplier],
              ["物料", material],
              ["生产订单", investigation.productionOrders[0] ?? null],
              ["客户订单", investigation.salesOrders[0] ?? null],
              ["风险事件", incident],
            ] as Array<[string, ObjectEntry | null]>).map(
              ([label, object]) => (
                <div key={String(label)} className="flex flex-wrap items-center gap-2 rounded-xl border border-ink/10 p-2">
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
              ),
            )}
          </div>
          {scorecard ? (
            <div className="mt-4 grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
              {([
                ["采购单数", scorecard.purchaseOrderCount],
                ["未清采购单", scorecard.openPurchaseOrderCount],
                ["收货满足率", scorecard.onTimeReceiptRate],
                ["缺陷率", scorecard.defectRate],
              ] as Array<[string, unknown]>).map(([label, value]) => (
                <div key={String(label)} className="rounded-lg border border-ink/10 bg-paper/40 p-2">
                  <p className="text-ink/40">{label}</p>
                  <p className="mt-1 text-sm font-semibold">
                    {typeof value === "number"
                      ? label === "收货满足率" || label === "缺陷率"
                        ? `${(value * 100).toFixed(1)}%`
                        : value
                      : "—"}
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-4 text-[11px] text-ink/40">供应商记分卡暂不可用。</p>
          )}
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">闭环动作</h3>
          <p className="mt-1 text-xs text-ink/45">每个动作都走预览 → 审批 → 执行 → 审计 → outbox 副作用。</p>
          <div className="mt-4 space-y-3">
            <div>
              <p className="mb-1 text-xs font-semibold">1 · 风险立案</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="OpenSupplyRiskIncident"
                label={incident ? "已立案" : "立案并记录影响"}
                disabled={!order || Boolean(incident)}
                parameters={{
                  purchaseOrder: ref(order),
                  supplierId: supplier?.primaryKey ?? "",
                  materialId: material?.primaryKey ?? "",
                  delayedDays: delay,
                  severity,
                  rootCause,
                  ownerId: owner,
                  impactAmount: order?.data?.totalAmount ?? null,
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">2 · 加急交付（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="ExpeditePurchaseOrder"
                label="发起加急"
                disabled={!incident || !order || text(order.data.status) !== "approved"}
                parameters={{
                  purchaseOrder: ref(order),
                  incidentId: incident?.primaryKey ?? "",
                  expectedDate: "2026-12-15",
                  reason: `供应商延迟 ${delay} 天，申请提前交付以降低客户违约风险`,
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">3 · 替代供应商（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="AssignAlternateSupplier"
                label="切换供方"
                disabled={!incident || !order || text(order.data.status) !== "approved"}
                parameters={{
                  purchaseOrder: ref(order),
                  incidentId: incident?.primaryKey ?? "",
                  alternateSupplierId: "SUP-00002",
                  reason: "原供方交期不可接受，切换到已认证替代供方",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">4 · 风险关闭</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="CloseSupplyRiskIncident"
                label="关闭风险"
                disabled={!incident || text(incident.data.status) === "closed"}
                parameters={{
                  incident: ref(incident),
                  rootCause,
                  responseNotes: "已完成受治理响应并写回 ERP，风险关闭。",
                }}
              />
            </div>
          </div>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <h3 className="text-base font-semibold">事件时间线</h3>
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
            <p className="mt-3 text-xs text-ink/45">尚未发起响应动作。</p>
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
              最近审计：{text(investigation.audits[0]?.eventType)} ·{" "}
              {formatDateTime(text(investigation.audits[0]?.createdAt), timezone)}
            </p>
          ) : null}
          <p className="mt-3 text-[10px] text-ink/35">
            数值来自 {number(scorecard?.purchaseOrderCount)} 张采购单的本体查询与影响链样本。
          </p>
        </Panel>
      </div>
    </div>
  );
}
