"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";

import {
  executeActionEntryAction,
  previewActionEntryAction,
} from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";
import { Badge, InlineCode, StatusBadge } from "@/components/ontology/ui";
import type {
  ActionExecution,
  ActionImpact,
  ActionPreview,
  ActionTarget,
  ActionTypeIndex,
} from "@/lib/api";
import {
  actionFields,
  actionIssueErrors,
  initialActionValues,
  parseActionParameters,
} from "@/lib/action-data";
import type { ActionField, ActionRequestResult } from "@/lib/action-data";
import type { SharedPropertyType } from "@/lib/object-data";

type ActionLauncherProps = {
  tenant: string;
  project: string;
  basePath: string;
  action: ActionTypeIndex;
  target: ActionTarget;
  sharedTypes: SharedPropertyType[];
};

export function ActionLauncher({
  tenant,
  project,
  basePath,
  action,
  target,
  sharedTypes,
}: ActionLauncherProps) {
  const router = useRouter();
  const parameters = action.config.parameters ?? [];
  const targetParameter =
    parameters.find(
      (parameter) =>
        parameter.dataType?.type === "objectRef" &&
        parameter.dataType.objectType === target.objectType &&
        !parameter.multiple,
    )?.name ?? null;
  const fields = actionFields(parameters, sharedTypes, targetParameter);
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>(() =>
    initialActionValues(fields),
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<
    Extract<ActionRequestResult<unknown>, { ok: false }> | null
  >(null);
  const [preview, setPreview] = useState<ActionPreview | null>(null);
  const [execution, setExecution] = useState<ActionExecution | null>(null);
  const [pending, setPending] = useState<"preview" | "execute" | null>(null);
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());
  const requiresApproval = Boolean(
    action.config.governance?.autonomy?.requiresHumanApproval,
  );

  function update(field: ActionField, value: string) {
    setValues((current) => ({ ...current, [field.name]: value }));
    setFieldErrors((current) => {
      if (!current[field.name]) {
        return current;
      }
      const next = { ...current };
      delete next[field.name];
      return next;
    });
    setPreview(null);
    setExecution(null);
    setIdempotencyKey(crypto.randomUUID());
  }

  function parametersOrErrors():
    | { ok: true; parameters: Record<string, unknown> }
    | { ok: false } {
    const parsed = parseActionParameters(fields, values, target);
    if (!parsed.ok) {
      setFieldErrors(parsed.errors);
      return { ok: false };
    }
    setFieldErrors({});
    return { ok: true, parameters: parsed.parameters };
  }

  async function runPreview(event: FormEvent) {
    event.preventDefault();
    setFailure(null);
    const parsed = parametersOrErrors();
    if (!parsed.ok) {
      return;
    }
    setPending("preview");
    try {
      const result = await previewActionEntryAction({
        tenant,
        project,
        actionType: action.apiName,
        parameters: parsed.parameters,
      });
      if (!result.ok) {
        setFailure(result);
        setFieldErrors(actionIssueErrors(result.details));
        setPreview(null);
        return;
      }
      setPreview(result.data);
    } finally {
      setPending(null);
    }
  }

  async function runExecute() {
    if (!preview) {
      setFailure({
        ok: false,
        code: "PREVIEW_REQUIRED",
        message: "请先预览并确认参数。",
        details: [],
      });
      return;
    }
    const parsed = parametersOrErrors();
    if (!parsed.ok) {
      return;
    }
    setFailure(null);
    setPending("execute");
    try {
      const result = await executeActionEntryAction({
        tenant,
        project,
        actionType: action.apiName,
        parameters: parsed.parameters,
        idempotencyKey,
      });
      if (!result.ok) {
        setFailure(result);
        setFieldErrors(actionIssueErrors(result.details));
        return;
      }
      setExecution(result.data);
      router.refresh();
    } finally {
      setPending(null);
    }
  }

  return (
    <div className="rounded-xl border border-ink/10 bg-paper/50">
      <div className="flex flex-wrap items-center gap-2 p-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-sm font-semibold">
              {action.config.displayName ?? action.apiName}
            </p>
            <InlineCode>{action.apiName}</InlineCode>
            {requiresApproval ? (
              <Badge tone="warning">需审批</Badge>
            ) : (
              <Badge tone="success">直接执行</Badge>
            )}
          </div>
          <p className="mt-1 line-clamp-2 text-xs leading-5 text-ink/50">
            {action.config.description ?? "暂无描述"}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setOpen((current) => !current)}
          className="ml-auto rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
        >
          {open ? "收起" : "执行动作"}
        </button>
      </div>

      {open ? (
        <div className="space-y-4 border-t border-ink/10 bg-white px-4 py-4">
          <form onSubmit={runPreview} className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2">
              {fields.map((field) =>
                field.isTarget ? (
                  <div key={field.name} className="md:col-span-2">
                    <p className="text-xs font-semibold text-ink/65">
                      {field.label}
                      <span className="ml-1 font-mono text-[10px] font-normal text-ink/35">
                        {field.name}
                      </span>
                    </p>
                    <div className="mt-1.5 rounded-xl border border-ink/10 bg-ink/[0.02] px-3 py-2.5 text-sm">
                      <span className="font-medium">{target.title}</span>
                      <span className="ml-2 font-mono text-[11px] text-ink/40">
                        {target.objectType} · {target.primaryKey}
                      </span>
                    </div>
                  </div>
                ) : (
                  <ActionFieldControl
                    key={field.name}
                    field={field}
                    value={values[field.name] ?? ""}
                    onChange={(value) => update(field, value)}
                    error={fieldErrors[field.name]}
                  />
                ),
              )}
            </div>

            {failure ? <FailureNotice failure={failure} /> : null}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="submit"
                disabled={pending !== null}
                className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink disabled:opacity-50"
              >
                {pending === "preview" ? "预览中…" : "预览 / 校验"}
              </button>
              <button
                type="button"
                onClick={runExecute}
                disabled={pending !== null || !preview}
                className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:opacity-40"
              >
                {pending === "execute" ? "执行中…" : "确认执行"}
              </button>
              <span className="text-[11px] text-ink/40">
                执行使用 Idempotency-Key；重复点击不会重复写入。
              </span>
            </div>
          </form>

          {preview ? (
            <div className="rounded-xl border border-accent/20 bg-accent/[0.04] p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="accent">预览通过</Badge>
                {preview.requiresApproval ? (
                  <Badge tone="warning">提交后进入审批</Badge>
                ) : (
                  <Badge tone="success">提交后立即执行</Badge>
                )}
                {preview.target ? (
                  <span className="font-mono text-[11px] text-ink/40">
                    {preview.target.objectType} · {preview.target.primaryKey}
                  </span>
                ) : null}
              </div>
              <div className="mt-3 grid gap-3 md:grid-cols-2">
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
                    规范化参数
                  </p>
                  <JsonBlock value={preview.input} />
                </div>
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
                    规则 / 副作用
                  </p>
                  <p className="mt-2 text-sm text-ink/60">
                    {preview.rules.length} 条规则 · {preview.sideEffects.length} 条副作用
                  </p>
                  {preview.approval ? (
                    <p className="mt-1 text-xs text-ink/45">
                      {preview.approval.stages && preview.approval.stages.length > 1
                        ? `${preview.approval.stages.length} 级串行审批 · 当前需 ${preview.approval.quorum ?? 1} 人`
                        : `需 ${preview.approval.quorum ?? 1} 人审批`}
                      {preview.approval.timeout
                        ? ` · 超时 ${preview.approval.timeout}`
                        : ""}
                    </p>
                  ) : null}
                </div>
              </div>
              {preview.impact ? <ImpactPreview impact={preview.impact} /> : null}
            </div>
          ) : null}

          {execution ? (
            <ExecutionResult
              execution={execution}
              basePath={basePath}
              target={target}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function ImpactPreview({ impact }: { impact: ActionImpact }) {
  const writeCount = impact.objects.length + impact.links.length;
  return (
    <div className="mt-4 rounded-xl border border-ink/10 bg-white/70 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/45">
          影响预览
        </p>
        <Badge>{writeCount} 处写入</Badge>
        <Badge tone="accent">{impact.sideEffects.length} 条副作用</Badge>
      </div>
      {impact.warnings.length > 0 ? (
        <ul className="mt-2 space-y-1 text-[11px] leading-5 text-amber-800">
          {impact.warnings.map((warning) => (
            <li key={warning}>· {warning}</li>
          ))}
        </ul>
      ) : null}
      {impact.objects.length > 0 ? (
        <div className="mt-3 space-y-2">
          {impact.objects.map((object, index) => (
            <div
              key={`${object.ruleIndex}-${object.objectType}-${object.primaryKey}-${index}`}
              className="rounded-lg border border-ink/10 px-3 py-2"
            >
              <p className="text-xs font-semibold">
                <span className="mr-2 rounded bg-ink/5 px-1.5 py-0.5 text-[10px]">
                  {object.operation === "create"
                    ? "新建"
                    : object.operation === "delete"
                      ? "归档"
                      : "更新"}
                </span>
                <span className="font-mono">{object.objectType}</span> · {object.primaryKey}
                <span className="ml-2 text-[10px] font-normal text-ink/40">
                  rev {object.revisionBefore} → {object.revisionAfter}
                </span>
              </p>
              {Object.entries(object.changes).length > 0 ? (
                <ul className="mt-2 space-y-1 text-[11px]">
                  {Object.entries(object.changes).map(([field, change]) => (
                    <li key={field} className="flex flex-wrap gap-2">
                      <span className="font-mono text-ink/55">{field}</span>
                      <span className="text-ink/40">
                        {formatImpactValue(change.before)} →{" "}
                      </span>
                      <span className="font-semibold text-emerald-700">
                        {formatImpactValue(change.after)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
      {impact.links.length > 0 ? (
        <div className="mt-3">
          <p className="text-[11px] font-semibold text-ink/45">关系</p>
          <ul className="mt-1 space-y-1 text-[11px]">
            {impact.links.map((link, index) => (
              <li key={`${link.ruleIndex}-${index}`}>
                {link.operation === "create" ? "新建" : "删除"} {link.linkType}：
                <span className="font-mono">
                  {link.from.objectType}/{link.from.primaryKey}
                </span>{" "}
                →{" "}
                <span className="font-mono">
                  {link.to.objectType}/{link.to.primaryKey}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {impact.sideEffects.length > 0 ? (
        <div className="mt-3">
          <p className="text-[11px] font-semibold text-ink/45">副作用 / outbox</p>
          <ul className="mt-1 space-y-1 text-[11px]">
            {impact.sideEffects.map((effect) => (
              <li key={effect.index} className="flex flex-wrap gap-2">
                <span className="font-mono text-accent">{effect.topic}</span>
                <span className="text-ink/45">{effect.delivery}</span>
                <span className="font-mono text-[10px] text-ink/35">
                  {effect.idempotencyKey}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function formatImpactValue(value: unknown): string {
  if (value === undefined || value === null) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function ActionFieldControl({
  field,
  value,
  onChange,
  error,
}: {
  field: ActionField;
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  const wide = field.inputKind === "json" || field.multiple;
  return (
    <label className={`block ${wide ? "md:col-span-2" : ""}`}>
      <span className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-ink/65">
        {field.label}
        {field.required ? <span className="text-rose-500">*</span> : null}
        <span className="font-mono text-[10px] font-normal text-ink/35">
          {field.resolvedType?.type ?? field.dataType?.type ?? "unknown"}
        </span>
        {field.multiple ? <Badge tone="warning">多个</Badge> : null}
      </span>
      {field.inputKind === "enum" ? (
        <select
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className={inputClass(error)}
        >
          <option value="">未设置</option>
          {field.values.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      ) : field.inputKind === "boolean" ? (
        <select
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className={inputClass(error)}
        >
          <option value="">未设置</option>
          <option value="true">true</option>
          <option value="false">false</option>
        </select>
      ) : field.multiple || field.inputKind === "json" ? (
        <textarea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={5}
          placeholder={
            field.multiple
              ? 'JSON 数组，例如 ["a", "b"]'
              : 'JSON，例如 {"amount": "120.00", "currency": "CNY"}'
          }
          className={`${inputClass(error)} font-mono text-xs`}
        />
      ) : (
        <input
          type={
            field.inputKind === "integer" || field.inputKind === "number"
              ? "number"
              : field.inputKind === "date"
                ? "date"
                : field.inputKind === "timestamp"
                  ? "datetime-local"
                  : field.inputKind === "time"
                    ? "time"
                    : "text"
          }
          step={field.inputKind === "integer" ? "1" : undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className={inputClass(error)}
        />
      )}
      {field.description ? (
        <span className="mt-1 block text-xs leading-5 text-ink/40">
          {field.description}
        </span>
      ) : null}
      {error ? <span className="mt-1 block text-xs text-rose-600">{error}</span> : null}
    </label>
  );
}

function FailureNotice({
  failure,
}: {
  failure: Extract<ActionRequestResult<unknown>, { ok: false }>;
}) {
  return (
    <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-3 text-sm text-rose-800">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="danger">{failure.code}</Badge>
        <span>{failure.message}</span>
      </div>
      {failure.details.length > 0 ? (
        <ul className="mt-2 space-y-1 text-xs">
          {failure.details.slice(0, 6).map((detail, index) => (
            <li key={`${detail.path ?? detail.code ?? "issue"}-${index}`}>
              {detail.path ? (
                <span className="font-mono text-rose-700/70">{detail.path}</span>
              ) : null}{" "}
              {detail.message ?? ""}
            </li>
          ))}
        </ul>
      ) : null}
      {failure.requestId ? (
        <p className="mt-2 text-xs text-rose-700/60">requestId {failure.requestId}</p>
      ) : null}
    </div>
  );
}

function ExecutionResult({
  execution,
  basePath,
  target,
}: {
  execution: ActionExecution;
  basePath: string;
  target: ActionTarget;
}) {
  const detailHref = `${basePath}/actions/executions/${encodeURIComponent(execution.id)}`;
  const objectHref = `${basePath}/data/${encodeURIComponent(
    target.objectType,
  )}/${encodeURIComponent(target.primaryKey)}`;
  return (
    <div className="rounded-xl border border-ink/10 bg-paper/60 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={execution.status} />
        <span className="font-mono text-[11px] text-ink/40">{execution.id}</span>
        <Link href={detailHref} className="ml-auto text-xs font-semibold text-accent">
          查看执行详情 →
        </Link>
      </div>
      {execution.approval ? (
        <p className="mt-2 text-xs text-ink/55">
          审批 {execution.approval.status} · {execution.approval.approvalCount}/
          {execution.approval.quorum} · 申请人 {execution.approval.requestedBy}
        </p>
      ) : null}
      {execution.error ? (
        <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
          <p className="font-mono">{String(execution.error.code ?? "ERROR")}</p>
          <p className="mt-1">{String(execution.error.message ?? "")}</p>
        </div>
      ) : null}
      {execution.result ? (
        <div className="mt-3">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
            执行结果
          </p>
          <JsonBlock value={execution.result} />
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-3 text-xs">
        <Link href={objectHref} className="font-semibold text-accent">
          返回对象
        </Link>
        <Link href={`${basePath}/actions/executions`} className="text-ink/50 hover:text-ink">
          执行日志
        </Link>
      </div>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  return (
    <pre className="mt-1 max-h-64 overflow-auto rounded-lg bg-ink/[0.04] p-3 font-mono text-[11px] leading-5 text-ink/70">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function inputClass(error?: string): string {
  return `mt-1.5 w-full rounded-xl border bg-paper px-3 py-2.5 text-sm outline-none transition focus:bg-white ${
    error ? "border-rose-300 focus:border-rose-400" : "border-ink/10 focus:border-accent/40"
  }`;
}
