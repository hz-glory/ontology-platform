"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import type { FormEvent } from "react";

import { executeBatchActionEntryAction } from "@/app/w/[tenant]/p/[project]/ontology/actions/actions";
import { restoreObjectEntryAction } from "@/app/w/[tenant]/p/[project]/ontology/data/actions";
import { RestoreObjectButton } from "@/components/ontology/data/RestoreObjectButton";
import { Badge } from "@/components/ontology/ui";
import type { ActionBatchResult, ActionTypeIndex, ObjectEntry } from "@/lib/api";
import {
  actionFields,
  actionIssueErrors,
  initialActionValues,
  parseActionParameters,
} from "@/lib/action-data";
import type { ActionField, ActionRequestResult } from "@/lib/action-data";
import { formatDateTime } from "@/lib/format";
import { formatObjectValue } from "@/lib/object-data";
import type { SharedPropertyType } from "@/lib/object-data";

const MAX_BATCH = 50;

type BatchObjectTableProps = {
  tenant: string;
  project: string;
  basePath: string;
  objectType: string;
  titleKey: string;
  primaryKeyName: string;
  items: ObjectEntry[];
  columns: { apiName: string; label: string }[];
  actions: ActionTypeIndex[];
  sharedTypes: SharedPropertyType[];
  showArchived?: boolean;
};

export function BatchObjectTable({
  tenant,
  project,
  basePath,
  objectType,
  titleKey,
  primaryKeyName,
  items,
  columns,
  actions,
  sharedTypes,
  showArchived = false,
}: BatchObjectTableProps) {
  const timezone = useTimezone();
  const router = useRouter();
  const activeItems = showArchived ? items.filter((item) => item.deletedAt === null) : items;
  const selectable = actions.length > 0 && activeItems.length > 0;
  const [selected, setSelected] = useState<Set<string>>(() => new Set());
  const [actionName, setActionName] = useState(() => actions[0]?.apiName ?? "");
  const action = actions.find((candidate) => candidate.apiName === actionName) ?? null;
  const targetParameter = action ? targetParameterFor(action, objectType) : null;
  const editableFields = useMemo(
    () =>
      action
        ? actionFields(action.config.parameters ?? [], sharedTypes, targetParameter).filter(
            (field) => !field.isTarget,
          )
        : [],
    [action, sharedTypes, targetParameter],
  );
  const [values, setValues] = useState<Record<string, string>>(() =>
    actions[0] ? initialActionValues(editableFieldsFor(actions[0], objectType, sharedTypes)) : {},
  );
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<
    Extract<ActionRequestResult<unknown>, { ok: false }> | null
  >(null);
  const [result, setResult] = useState<ActionBatchResult | null>(null);
  const [pending, setPending] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState(() => crypto.randomUUID());

  const pageKeys = activeItems.map((item) => item.primaryKey);
  const allSelected = pageKeys.length > 0 && pageKeys.every((key) => selected.has(key));
  const selection = pageKeys.filter((key) => selected.has(key));
  const overLimit = selection.length > MAX_BATCH;

  function toggle(key: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
    resetOutcome();
  }

  function toggleAll() {
    setSelected(allSelected ? new Set() : new Set(pageKeys));
    resetOutcome();
  }

  function chooseAction(name: string) {
    const next = actions.find((candidate) => candidate.apiName === name) ?? null;
    setActionName(name);
    setValues(
      next ? initialActionValues(editableFieldsFor(next, objectType, sharedTypes)) : {},
    );
    setFieldErrors({});
    resetOutcome();
  }

  function updateValue(field: ActionField, value: string) {
    setValues((current) => ({ ...current, [field.name]: value }));
    setFieldErrors((current) => {
      if (!current[field.name]) {
        return current;
      }
      const next = { ...current };
      delete next[field.name];
      return next;
    });
    resetOutcome();
  }

  function resetOutcome() {
    setFailure(null);
    setResult(null);
    setIdempotencyKey(crypto.randomUUID());
  }

  async function runBatch(event: FormEvent) {
    event.preventDefault();
    if (!action || selection.length === 0 || overLimit) {
      return;
    }
    const parsed = parseActionParameters(editableFields, values, null);
    if (!parsed.ok) {
      setFieldErrors(parsed.errors);
      return;
    }
    setFieldErrors({});
    setFailure(null);
    setPending(true);
    try {
      const response = await executeBatchActionEntryAction({
        tenant,
        project,
        objectType,
        actionType: action.apiName,
        primaryKeys: selection,
        parameters: parsed.parameters,
        idempotencyKey,
      });
      if (!response.ok) {
        setFailure(response);
        setFieldErrors(actionIssueErrors(response.details));
        return;
      }
      setResult(response.data);
      setSelected(new Set());
      setIdempotencyKey(crypto.randomUUID());
      router.refresh();
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="bg-white">
      {selectable && selection.length > 0 ? (
        <form onSubmit={runBatch} className="space-y-4 border-b border-ink/10 bg-accent/[0.04] p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="accent">已选 {selection.length} 个对象</Badge>
            <button
              type="button"
              onClick={() => {
                setSelected(new Set());
                resetOutcome();
              }}
              className="text-xs font-medium text-ink/50 hover:text-ink"
            >
              清除选择
            </button>
            {overLimit ? (
              <span className="text-xs font-semibold text-rose-600">
                单次最多 {MAX_BATCH} 个对象，请减少选择。
              </span>
            ) : null}
          </div>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,260px)_1fr]">
            <div className="space-y-2">
              <label className="block text-xs font-semibold text-ink/65">
                批量动作
                <select
                  value={actionName}
                  onChange={(event) => chooseAction(event.target.value)}
                  className="mt-1.5 w-full rounded-xl border border-ink/10 bg-paper px-3 py-2.5 text-sm outline-none transition focus:border-accent/40 focus:bg-white"
                >
                  {actions.map((candidate) => (
                    <option key={candidate.apiName} value={candidate.apiName}>
                      {candidate.config.displayName ?? candidate.apiName}
                    </option>
                  ))}
                </select>
              </label>
              {action?.config.description ? (
                <p className="text-xs leading-5 text-ink/45">{action.config.description}</p>
              ) : null}
              <p className="text-[11px] leading-5 text-ink/40">
                共享参数只填一次；每个对象生成独立执行记录、审计与副作用。
              </p>
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              {editableFields.length === 0 ? (
                <p className="text-xs text-ink/45 sm:col-span-2">
                  该动作没有额外参数，直接提交即可。
                </p>
              ) : null}
              {editableFields.map((field) => (
                <BatchField
                  key={field.name}
                  field={field}
                  value={values[field.name] ?? ""}
                  onChange={(value) => updateValue(field, value)}
                  error={fieldErrors[field.name]}
                />
              ))}
            </div>
          </div>

          {failure ? (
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
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              disabled={pending || overLimit}
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:opacity-40"
            >
              {pending ? "批量执行中…" : `执行 ${selection.length} 个对象`}
            </button>
            <span className="text-[11px] text-ink/40">
              使用 Idempotency-Key；重放不会重复执行，单项失败不会中断批次。
            </span>
          </div>
        </form>
      ) : null}

      {result ? (
        <div className="border-b border-ink/10 bg-white p-4">
          <BatchResult result={result} basePath={basePath} />
        </div>
      ) : null}

      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead className="bg-ink/[0.02] text-xs uppercase tracking-[0.14em] text-ink/40">
            <tr>
              {selectable ? (
                <th className="w-10 px-3 py-4">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleAll}
                    aria-label="全选当前页对象"
                    className="h-4 w-4 rounded border-ink/20"
                  />
                </th>
              ) : null}
              <th className="px-5 py-4 font-medium">标题 / 主键</th>
              {columns.map((column) => (
                <th key={column.apiName} className="px-5 py-4 font-medium">
                  {column.label}
                </th>
              ))}
              <th className="px-5 py-4 font-medium">更新时间</th>
              {showArchived ? <th className="px-5 py-4 font-medium">归档</th> : null}
            </tr>
          </thead>
          <tbody className="divide-y divide-ink/5">
            {items.map((item) => {
              const detailHref = `${basePath}/data/${encodeURIComponent(
                objectType,
              )}/${encodeURIComponent(item.primaryKey)}`;
              const isSelected = selected.has(item.primaryKey);
              return (
                <tr
                  key={item.id}
                  className={`align-top transition ${
                    isSelected ? "bg-accent/[0.05]" : "hover:bg-paper/70"
                  }`}
                >
                  {selectable ? (
                    <td className="px-3 py-4">
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => toggle(item.primaryKey)}
                        aria-label={`选择 ${item.title}`}
                        disabled={item.deletedAt !== null}
                        className="h-4 w-4 rounded border-ink/20 disabled:opacity-30"
                      />
                    </td>
                  ) : null}
                  <td className="px-5 py-4">
                    <Link href={detailHref} className="font-medium hover:text-accent">
                      {item.title}
                    </Link>
                    {item.deletedAt !== null ? (
                      <Badge tone="warning">已归档</Badge>
                    ) : null}
                    {titleKey !== primaryKeyName ? (
                      <p className="mt-1 font-mono text-[11px] text-ink/40">
                        {item.primaryKey}
                      </p>
                    ) : null}
                  </td>
                  {columns.map((column) => (
                    <td key={column.apiName} className="px-5 py-4 text-ink/70">
                      <span className="line-clamp-2">
                        {formatObjectValue(item.data[column.apiName])}
                      </span>
                    </td>
                  ))}
                  <td className="px-5 py-4 text-xs text-ink/45">
                    {formatDateTime(item.updatedAt, timezone)}
                  </td>
                  {showArchived ? (
                    <td className="px-5 py-4">
                      {item.deletedAt !== null ? (
                        <RestoreObjectButton
                          tenant={tenant}
                          project={project}
                          objectType={objectType}
                          primaryKey={item.primaryKey}
                          objectLabel={item.title}
                          revision={item.revision}
                        />
                      ) : (
                        <span className="text-xs text-ink/30">—</span>
                      )}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function BatchResult({ result, basePath }: { result: ActionBatchResult; basePath: string }) {
  return (
    <div className="rounded-xl border border-ink/10 bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={result.failed === 0 ? "success" : "warning"}>批量执行完成</Badge>
        <span className="text-sm font-semibold">
          {result.succeeded}/{result.total} 成功
        </span>
        {result.failed > 0 ? (
          <span className="text-sm text-rose-600">{result.failed} 个失败</span>
        ) : null}
        <Link
          href={`${basePath}/actions/executions`}
          className="ml-auto text-xs font-semibold text-accent"
        >
          执行日志 →
        </Link>
      </div>

      {result.failures.length > 0 ? (
        <div className="mt-3 overflow-hidden rounded-lg border border-rose-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-rose-50 text-rose-900/70">
              <tr>
                <th className="px-3 py-2 font-medium">对象</th>
                <th className="px-3 py-2 font-medium">错误码</th>
                <th className="px-3 py-2 font-medium">说明</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-rose-100">
              {result.failures.map((failure) => (
                <tr key={failure.primaryKey}>
                  <td className="px-3 py-2 font-mono">{failure.primaryKey}</td>
                  <td className="px-3 py-2 font-mono text-rose-700">{failure.code}</td>
                  <td className="px-3 py-2 text-ink/60">{failure.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {result.executions.length > 0 ? (
        <ul className="mt-3 max-h-48 space-y-1 overflow-auto text-xs">
          {result.executions.map((execution) => (
            <li key={execution.id} className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-ink/40">{execution.target?.primaryKey}</span>
              <Badge tone={execution.status === "succeeded" ? "success" : "neutral"}>
                {execution.status === "pending_approval" ? "待审批" : execution.status}
              </Badge>
              <Link
                href={`${basePath}/actions/executions/${encodeURIComponent(execution.id)}`}
                className="text-accent hover:underline"
              >
                查看执行
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function BatchField({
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
  const className = `mt-1.5 w-full rounded-xl border bg-paper px-3 py-2 text-sm outline-none transition focus:bg-white ${
    error ? "border-rose-300 focus:border-rose-400" : "border-ink/10 focus:border-accent/40"
  }`;
  return (
    <label className={`block ${wide ? "sm:col-span-2" : ""}`}>
      <span className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-ink/65">
        {field.label}
        {field.required ? <span className="text-rose-500">*</span> : null}
        <span className="font-mono text-[10px] font-normal text-ink/35">
          {field.resolvedType?.type ?? field.dataType?.type ?? "unknown"}
        </span>
        {field.multiple ? <Badge tone="warning">多个</Badge> : null}
      </span>
      {field.inputKind === "enum" ? (
        <select value={value} onChange={(event) => onChange(event.target.value)} className={className}>
          <option value="">未设置</option>
          {field.values.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      ) : field.inputKind === "boolean" ? (
        <select value={value} onChange={(event) => onChange(event.target.value)} className={className}>
          <option value="">未设置</option>
          <option value="true">true</option>
          <option value="false">false</option>
        </select>
      ) : field.multiple || field.inputKind === "json" ? (
        <textarea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={3}
          placeholder={
            field.multiple
              ? 'JSON 数组，例如 ["a", "b"]'
              : 'JSON，例如 {"amount": "120.00"}'
          }
          className={`${className} font-mono text-xs`}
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
          className={className}
        />
      )}
      {error ? <span className="mt-1 block text-xs text-rose-600">{error}</span> : null}
    </label>
  );
}

function targetParameterFor(action: ActionTypeIndex, objectType: string): string | null {
  return (
    (action.config.parameters ?? []).find(
      (parameter) =>
        parameter.dataType?.type === "objectRef" &&
        parameter.dataType.objectType === objectType &&
        !parameter.multiple,
    )?.name ?? null
  );
}

function editableFieldsFor(
  action: ActionTypeIndex,
  objectType: string,
  sharedTypes: SharedPropertyType[],
): ActionField[] {
  return actionFields(
    action.config.parameters ?? [],
    sharedTypes,
    targetParameterFor(action, objectType),
  ).filter((field) => !field.isTarget);
}