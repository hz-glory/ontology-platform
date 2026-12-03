"use client";

import { useState } from "react";
import Link from "next/link";

import { IncidentStepButton } from "@/components/ontology/quality/IncidentStepButton";
import { Badge, Panel } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import type { ActionTypeIndex, EquipmentRiskInvestigation, ObjectEntry } from "@/lib/api";

type Props = {
  tenant: string;
  project: string;
  basePath: string;
  machine: string;
  investigation: EquipmentRiskInvestigation;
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

function pct(value: unknown): string {
  return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—";
}

export function EquipmentRiskBoard({
  tenant,
  project,
  basePath,
  machine,
  investigation,
  risks,
  actionTypes,
  timezone,
}: Props) {
  const [selected, setSelected] = useState(machine);
  const risk = investigation.risk;
  const order = investigation.maintenanceOrder;
  const oee = investigation.oee;
  const downtimeMinutes = investigation.downtime.reduce(
    (sum, item) => sum + (typeof item.data.durationMinutes === "number" ? item.data.durationMinutes : 0),
    0,
  );
  const riskLevel = downtimeMinutes > 600 ? "critical" : downtimeMinutes > 300 ? "high" : "medium";
  const riskScore = Math.min(0.99, Math.max(0.05, downtimeMinutes / 1000));
  const oeeBefore = typeof oee?.oee === "number" ? oee.oee : 0.5;

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">预测性维护闭环</h3>
            <p className="mt-1 text-xs text-ink/45">
              设备 {machine} · 停机 {investigation.downtime.length} 次 / {downtimeMinutes} 分钟 · OEE {pct(oee?.oee)}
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
        <h3 className="text-base font-semibold">选择设备</h3>
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const next = new FormData(event.currentTarget).get("machine");
            if (typeof next === "string" && next.trim()) {
              setSelected(next.trim());
              window.location.href = `${basePath}/maintenance?machine=${encodeURIComponent(next.trim())}`;
            }
          }}
        >
          <input
            name="machine"
            defaultValue={selected}
            placeholder="MCH-00001"
            className="rounded-lg border border-ink/15 px-3 py-2 text-sm"
          />
          <button type="submit" className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white">
            诊断
          </button>
        </form>
        {risks.length > 0 ? (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {risks.map((item) => (
              <a
                key={item.id}
                href={`${basePath}/maintenance?machine=${encodeURIComponent(text(item.data.machineId))}`}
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
          <h3 className="text-base font-semibold">诊断证据</h3>
          <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
            {[
              ["可用率", pct(oee?.availability)],
              ["绩效", pct(oee?.performance)],
              ["质量", pct(oee?.quality)],
              ["停机分钟", downtimeMinutes],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-lg border border-ink/10 bg-paper/40 p-2">
                <p className="text-ink/40">{label}</p>
                <p className="mt-1 text-sm font-semibold">{value}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 space-y-2">
            {([
              ["设备", investigation.machine],
              ["预测风险", risk],
              ["维修工单", order],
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
          <p className="mt-4 text-[11px] leading-5 text-ink/50">
            信号摘要来自停机历史与已发布的 <code className="font-mono">GetMachineOee</code> 查询；维修完成后再次读取同一查询验证 OEE 变化。
          </p>
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">闭环动作</h3>
          <p className="mt-1 text-xs text-ink/45">每个动作都走预览 → 审批 → 执行 → 审计 → outbox 副作用。</p>
          <div className="mt-4 space-y-3">
            <div>
              <p className="mb-1 text-xs font-semibold">1 · 预测风险识别</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="DetectEquipmentRisk"
                label={risk ? "已识别" : "生成风险信号"}
                disabled={!investigation.machine || Boolean(risk)}
                parameters={{
                  machine: ref(investigation.machine),
                  riskLevel,
                  riskScore,
                  signalSummary: `停机 ${downtimeMinutes} 分钟，OEE ${pct(oee?.oee)}，需预测性维护`,
                  downtimeMinutes,
                  oeeBefore,
                  predictedFailureAt: "2026-12-20T00:00:00Z",
                  ownerId: "EMP-00232",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">2 · 预测性维修排程（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="SchedulePredictiveMaintenance"
                label="安排维修"
                disabled={!risk || Boolean(order) || text(risk.data.status) !== "detected"}
                parameters={{
                  risk: ref(risk),
                  machineId: machine,
                  scheduledStart: "2026-12-15T00:00:00Z",
                  technicianId: "EMP-00232",
                  notes: "基于停机与 OEE 信号的预测性维护",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">3 · 维修完成</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="CompleteMaintenanceOrder"
                label="标记完成"
                disabled={!order || text(order.data.status) !== "scheduled"}
                parameters={{
                  maintenanceOrder: ref(order),
                  resultNotes: "已完成预测性维护，设备恢复运行",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">4 · OEE 验证并关闭</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="VerifyEquipmentRisk"
                label="验证关闭"
                disabled={!risk || text(risk.data.status) === "closed"}
                parameters={{
                  risk: ref(risk),
                  oeeAfter: Math.min(0.99, oeeBefore + 0.12),
                  verificationNotes: "维修后 OEE 回升，风险关闭",
                }}
              />
            </div>
          </div>
        </Panel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <h3 className="text-base font-semibold">停机与工单时间线</h3>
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
          {investigation.downtime.length > 0 ? (
            <p className="mt-3 text-[11px] text-ink/50">
              最近停机：{text(investigation.downtime[0].data.reasonCode)} · {String(investigation.downtime[0].data.durationMinutes ?? "—")} 分钟 ·{" "}
              {formatDateTime(text(investigation.downtime[0].data.startedAt), timezone)}
            </p>
          ) : null}
        </Panel>
        <Panel>
          <h3 className="text-base font-semibold">执行与审计</h3>
          {investigation.actions.length === 0 ? (
            <p className="mt-3 text-xs text-ink/45">尚未发起维护响应动作。</p>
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
