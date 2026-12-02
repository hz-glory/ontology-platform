"use client";

import { useState } from "react";
import Link from "next/link";

import { IncidentStepButton } from "@/components/ontology/quality/IncidentStepButton";
import { Badge, Panel } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import type {
  ActionTypeIndex,
  IncidentInvestigation,
  ObjectEntry,
} from "@/lib/api";

type Props = {
  tenant: string;
  project: string;
  basePath: string;
  inspectionKey: string;
  investigation: IncidentInvestigation;
  incidents: ObjectEntry[];
  actionTypes: ActionTypeIndex[];
  timezone: string;
};

function ref(object: ObjectEntry | null) {
  if (!object) return null;
  return { objectType: object.objectType, primaryKey: object.primaryKey, title: object.title, revision: object.revision };
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export function QualityIncidentBoard({
  tenant,
  project,
  basePath,
  inspectionKey,
  investigation,
  incidents,
  actionTypes,
  timezone,
}: Props) {
  const [selected, setSelected] = useState(inspectionKey);
  const action = (name: string) => actionTypes.find((item) => item.apiName === name);
  const incident = investigation.incident;
  const batch = investigation.batch;
  const inspection = investigation.inspection;
  const defect = investigation.defects[0] ?? null;
  const owner = text(defect?.data?.ownerId) || "EMP-00001";
  const rootCause = text(defect?.data?.defectCode) || "D-FIT";
  const reason = `质量事故 ${inspectionKey}：${text(defect?.data?.description) || "检验失败"}`;

  return (
    <div className="space-y-6">
      <Panel>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold">事故闭环状态</h3>
            <p className="mt-1 text-xs text-ink/45">
              检验 {inspectionKey} · 批次 {batch?.primaryKey ?? "—"} · 工单 {investigation.workOrder?.primaryKey ?? "—"}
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
        <ol className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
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
        <h3 className="text-base font-semibold">选择调查对象</h3>
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const next = new FormData(event.currentTarget).get("inspection");
            if (typeof next === "string" && next.trim()) {
              setSelected(next.trim());
              window.location.href = `${basePath}/quality/incidents?inspection=${encodeURIComponent(next.trim())}`;
            }
          }}
        >
          <input
            name="inspection"
            defaultValue={selected}
            placeholder="QI-00001"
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
                href={`${basePath}/quality/incidents?inspection=${encodeURIComponent(text(item.data.qualityInspectionId))}`}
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
          <h3 className="text-base font-semibold">对象链</h3>
          <div className="mt-3 space-y-2">
            {([
              ["失败检验", inspection],
              ["缺陷", defect],
              ["批次", batch],
              ["工单", investigation.workOrder],
              ["设备", investigation.machine],
              ["事故", incident],
            ] as Array<[string, ObjectEntry | null]>).map(([label, object]) => (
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
            ))}
          </div>
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">闭环动作</h3>
          <p className="mt-1 text-xs text-ink/45">每个动作都走既有预览 → 审批 → 执行 → 审计路径。</p>
          <div className="mt-4 space-y-3">
            <div>
              <p className="mb-1 text-xs font-semibold">1 · 事故立案</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="OpenQualityIncident"
                label={incident ? "已立案" : "立案并关联证据"}
                disabled={!inspection || !defect || !batch || Boolean(incident)}
                parameters={{
                  inspection: ref(inspection),
                  defectId: defect?.primaryKey ?? "",
                  severity: text(defect?.data?.severity) || "critical",
                  rootCauseCode: rootCause,
                  ownerId: owner,
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">2 · 批次隔离（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="QuarantineBatch"
                label={text(batch?.data?.status) === "quarantined" ? "已隔离" : "发起隔离"}
                disabled={!batch || text(batch.data.status) !== "released"}
                parameters={{ batch: ref(batch), reason }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">3 · 复检放行（admin 审批）</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="ReinspectBatch"
                label="记录复检并放行"
                disabled={!incident || !batch || text(batch.data.status) !== "quarantined"}
                parameters={{
                  incidentId: incident?.primaryKey ?? "",
                  batch: ref(batch),
                  result: "pass",
                  sampleSize: 50,
                  defectCount: 0,
                  inspectorId: text(inspection?.data?.inspectorId) || "EMP-00193",
                  notes: "复检合格，缺陷已消除，批准放行",
                }}
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-semibold">4 · 事故关闭</p>
              <IncidentStepButton
                tenant={tenant}
                project={project}
                basePath={basePath}
                actionType="CloseQualityIncident"
                label="关闭事故"
                disabled={!incident || text(incident.data.status) !== "released"}
                parameters={{
                  incident: ref(incident),
                  rootCauseCode: rootCause,
                  resolutionNotes: "已隔离、复检并放行；根因已记录。",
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
                  <span className="ml-auto text-[10px] text-ink/35">
                    {String(item.at ?? item.createdAt ?? "")}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Panel>

        <Panel>
          <h3 className="text-base font-semibold">证据与执行</h3>
          {investigation.attachments.length === 0 ? (
            <p className="mt-3 text-xs text-ink/45">暂无附件。可在对象详情上传检验照片后到此复核。</p>
          ) : (
            <ul className="mt-3 space-y-1">
              {investigation.attachments.map((item) => (
                <li key={item.id} className="text-xs text-ink/60">
                  {item.objectType} · {item.filename}
                </li>
              ))}
            </ul>
          )}
          {investigation.actions.length > 0 ? (
            <ul className="mt-3 space-y-1">
              {investigation.actions.slice(0, 8).map((item) => (
                <li key={String(item.id)} className="text-[11px] text-ink/55">
                  {String(item.actionType)} · {String(item.status)}
                </li>
              ))}
            </ul>
          ) : null}
          {investigation.audits.length > 0 ? (
            <p className="mt-3 text-[11px] text-ink/40">
              最近审计：{text(investigation.audits[0]?.eventType)} ·{" "}
              {formatDateTime(text(investigation.audits[0]?.createdAt), timezone)}
            </p>
          ) : null}
        </Panel>
      </div>
    </div>
  );
}
