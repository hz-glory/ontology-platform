"use client";

import { useState } from "react";
import type { FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { Badge } from "@/components/ontology/ui";
import type { ObjectMutationResult } from "@/app/w/[tenant]/p/[project]/ontology/data/actions";
import {
  createObjectEntryAction,
  updateObjectEntryAction,
} from "@/app/w/[tenant]/p/[project]/ontology/data/actions";
import type { ObjectField } from "@/lib/object-data";

type ObjectFormProps = {
  mode: "create" | "edit";
  tenant: string;
  project: string;
  basePath: string;
  objectType: string;
  objectLabel: string;
  fields: ObjectField[];
  primaryKey?: string;
  revision?: number;
  initialData?: Record<string, unknown>;
};

export function ObjectForm({
  mode,
  tenant,
  project,
  basePath,
  objectType,
  objectLabel,
  fields,
  primaryKey,
  revision,
  initialData,
}: ObjectFormProps) {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>(() => {
    const initial: Record<string, string> = {};
    for (const field of fields) {
      initial[field.apiName] = initialInputValue(field, initialData?.[field.apiName]);
    }
    return initial;
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [failure, setFailure] = useState<ObjectMutationResult | null>(null);
  const [pending, setPending] = useState(false);
  const [idempotencyKey] = useState(() => crypto.randomUUID());

  function update(field: ObjectField, value: string) {
    setValues((current) => ({ ...current, [field.apiName]: value }));
    setErrors((current) => {
      if (!current[field.apiName]) {
        return current;
      }
      const next = { ...current };
      delete next[field.apiName];
      return next;
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setFailure(null);

    const nextErrors: Record<string, string> = {};
    const data: Record<string, unknown> = {};
    for (const field of fields) {
      const raw = values[field.apiName] ?? "";
      if (field.required && raw.trim() === "") {
        nextErrors[field.apiName] = "必填字段";
        continue;
      }
      const parsed = parseFieldValue(field, raw, mode);
      if (!parsed.ok) {
        nextErrors[field.apiName] = parsed.message;
        continue;
      }
      if (!parsed.omit) {
        data[field.apiName] = parsed.value;
      }
    }
    if (Object.keys(nextErrors).length > 0) {
      setErrors(nextErrors);
      return;
    }

    setPending(true);
    try {
      const result =
        mode === "create"
          ? await createObjectEntryAction({
              tenant,
              project,
              objectType,
              data,
              idempotencyKey,
            })
          : await updateObjectEntryAction({
              tenant,
              project,
              objectType,
              primaryKey: primaryKey ?? "",
              data,
              revision: revision ?? 0,
              idempotencyKey,
            });

      if (result.ok) {
        router.push(
          `${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(
            result.object.primaryKey,
          )}`,
        );
        router.refresh();
        return;
      }

      setFailure(result);
      const fieldErrors: Record<string, string> = {};
      for (const detail of result.details) {
        if (typeof detail.path === "string" && detail.path.startsWith("data.")) {
          const field = detail.path.slice("data.".length).split(".")[0].split("[")[0];
          fieldErrors[field] = detail.message ?? detail.code ?? "字段校验失败";
        }
      }
      setErrors(fieldErrors);
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="space-y-5">
      <div className="grid gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm md:grid-cols-2">
        {fields.map((field) => (
          <FieldControl
            key={field.apiName}
            field={field}
            value={values[field.apiName] ?? ""}
            onChange={(value) => update(field, value)}
            error={errors[field.apiName]}
          />
        ))}
      </div>

      {failure && !failure.ok ? (
        <div className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="danger">{failure.code}</Badge>
            <span>{failure.message}</span>
          </div>
          {failure.code === "VERSION_CONFLICT" ? (
            <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
              <span>
                对象已被他人修改
                {failure.conflictRevision !== undefined
                  ? `（当前 revision ${failure.conflictRevision}）`
                  : ""}
                ，请重新加载后再编辑。
              </span>
              <button
                type="button"
                onClick={() => window.location.reload()}
                className="rounded-lg bg-rose-600 px-3 py-1.5 font-semibold text-white"
              >
                重新加载
              </button>
              {primaryKey ? (
                <Link
                  href={`${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}`}
                  className="font-semibold text-rose-700 underline"
                >
                  返回详情
                </Link>
              ) : null}
            </div>
          ) : null}
          {failure.requestId ? (
            <p className="mt-2 text-xs text-rose-700/60">requestId {failure.requestId}</p>
          ) : null}
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs leading-5 text-ink/45">
          {mode === "edit"
            ? "编辑通过系统数据录入动作提交，需要 If-Match revision；并发修改会返回 VERSION_CONFLICT。"
            : `新建 ${objectLabel} 通过系统数据录入动作提交，需要 Idempotency-Key。`}
        </p>
        <div className="flex items-center gap-2">
          <Link
            href={
              mode === "edit" && primaryKey
                ? `${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}`
                : `${basePath}/data/${encodeURIComponent(objectType)}`
            }
            className="rounded-lg border border-ink/10 px-4 py-2 text-xs font-medium text-ink/60 hover:bg-ink/5"
          >
            取消
          </Link>
          <button
            type="submit"
            disabled={pending}
            className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            {pending ? "提交中…" : mode === "create" ? "创建对象" : "保存修改"}
          </button>
        </div>
      </div>
    </form>
  );
}

function FieldControl({
  field,
  value,
  onChange,
  error,
}: {
  field: ObjectField;
  value: string;
  onChange: (value: string) => void;
  error?: string;
}) {
  const wide = field.inputKind === "json";
  return (
    <label className={`block ${wide ? "md:col-span-2" : ""}`}>
      <span className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-ink/65">
        {field.label}
        {field.required ? <span className="text-rose-500">*</span> : null}
        <span className="font-mono text-[10px] font-normal text-ink/35">
          {field.dataType?.type ?? "unknown"}
        </span>
        {field.sensitive ? <Badge tone="warning">敏感</Badge> : null}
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
      ) : field.inputKind === "json" ? (
        <textarea
          value={value}
          onChange={(event) => onChange(event.target.value)}
          rows={5}
          placeholder='JSON，例如 {"amount": "120.00", "currency": "CNY"}'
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
          placeholder={field.inputKind === "timestamp" ? "选择日期时间" : undefined}
          className={inputClass(error)}
        />
      )}
      {field.description ? (
        <span className="mt-1 block text-xs leading-5 text-ink/40">
          {field.description}
        </span>
      ) : null}
      {field.inputKind === "json" ? (
        <span className="mt-1 block text-xs leading-5 text-ink/40">
          复杂类型使用 JSON 输入；表单不渲染的结构仍由 API 校验。
        </span>
      ) : null}
      {error ? <span className="mt-1 block text-xs text-rose-600">{error}</span> : null}
    </label>
  );
}

function inputClass(error?: string): string {
  return `mt-1.5 w-full rounded-xl border bg-paper px-3 py-2.5 text-sm outline-none transition focus:bg-white ${
    error ? "border-rose-300 focus:border-rose-400" : "border-ink/10 focus:border-accent/40"
  }`;
}

function initialInputValue(field: ObjectField, value: unknown): string {
  const current = value === undefined ? field.defaultValue : value;
  if (current === null || current === undefined) {
    return "";
  }
  if (field.inputKind === "json") {
    return typeof current === "string" ? current : JSON.stringify(current, null, 2);
  }
  if (field.inputKind === "boolean") {
    return current === true ? "true" : current === false ? "false" : "";
  }
  if (field.inputKind === "timestamp" && typeof current === "string") {
    return timestampForInput(current);
  }
  return String(current);
}

function timestampForInput(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) {
    return value;
  }
  const local = new Date(parsed.getTime() - parsed.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

function parseFieldValue(
  field: ObjectField,
  raw: string,
  mode: "create" | "edit",
):
  | { ok: true; omit: true }
  | { ok: true; omit: false; value: unknown }
  | { ok: false; message: string } {
  const value = raw.trim();
  if (value === "") {
    if (mode === "edit" && !field.required) {
      return { ok: true, omit: false, value: null };
    }
    return { ok: true, omit: true };
  }

  switch (field.inputKind) {
    case "integer": {
      const parsed = Number(value);
      if (!Number.isInteger(parsed)) {
        return { ok: false, message: "请输入整数" };
      }
      return { ok: true, omit: false, value: parsed };
    }
    case "number": {
      const parsed = Number(value);
      if (!Number.isFinite(parsed)) {
        return { ok: false, message: "请输入有效数字" };
      }
      return { ok: true, omit: false, value: parsed };
    }
    case "boolean":
      return { ok: true, omit: false, value: value === "true" };
    case "timestamp": {
      const parsed = new Date(value);
      if (Number.isNaN(parsed.getTime())) {
        return { ok: false, message: "请输入有效时间" };
      }
      return { ok: true, omit: false, value: parsed.toISOString() };
    }
    case "json": {
      try {
        return { ok: true, omit: false, value: JSON.parse(value) };
      } catch {
        return { ok: false, message: "JSON 格式不正确" };
      }
    }
    default:
      return { ok: true, omit: false, value };
  }
}
