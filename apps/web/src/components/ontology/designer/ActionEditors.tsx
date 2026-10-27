"use client";

import type { PrincipalSetDefinition } from "@/lib/ontology-designer";
import { PRINCIPAL_FIELDS } from "@/lib/ontology-designer";

import { Badge } from "@/components/ontology/ui";
import { TextField } from "@/components/ontology/designer/DesignerFields";
import { fieldInputClass } from "@/components/ontology/designer/DesignerFields";

export function KeyValueEditor({
  label,
  value,
  onChange,
  hint,
  addLabel = "添加字段",
}: {
  label: string;
  value: Record<string, unknown> | undefined;
  onChange: (next: Record<string, unknown>) => void;
  hint?: string;
  addLabel?: string;
}) {
  const entries = Object.entries(value ?? {});

  function updateKey(index: number, nextKey: string) {
    const next = [...entries];
    next[index] = [nextKey, next[index][1]];
    onChange(Object.fromEntries(next));
  }

  function updateValue(index: number, text: string) {
    const next = [...entries];
    next[index] = [next[index][0], parseValueText(text)];
    onChange(Object.fromEntries(next));
  }

  function remove(index: number) {
    onChange(Object.fromEntries(entries.filter((_, entryIndex) => entryIndex !== index)));
  }

  function add() {
    let index = entries.length + 1;
    let key = `field${index}`;
    const existing = new Set(entries.map(([entryKey]) => entryKey));
    while (existing.has(key)) {
      index += 1;
      key = `field${index}`;
    }
    onChange(Object.fromEntries([...entries, [key, ""]]));
  }

  return (
    <div className="rounded-xl border border-ink/10 bg-white p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-[0.12em] text-ink/45">
          {label}
        </span>
        <Badge>{entries.length}</Badge>
        <button
          type="button"
          onClick={add}
          className="ml-auto rounded-lg border border-ink/10 bg-white px-2.5 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
        >
          + {addLabel}
        </button>
      </div>
      {hint ? <p className="mt-2 text-xs leading-5 text-ink/40">{hint}</p> : null}
      {entries.length === 0 ? (
        <p className="mt-3 text-xs leading-5 text-ink/40">暂无字段。</p>
      ) : (
        <div className="mt-3 space-y-2">
          {entries.map(([key, entryValue], index) => (
            <div key={index} className="grid gap-2 md:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)_auto]">
              <input
                value={key}
                onChange={(event) => updateKey(index, event.target.value)}
                aria-label={`${label} key ${index + 1}`}
                placeholder="key"
                className={`${fieldInputClass} font-mono text-xs`}
              />
              <input
                value={formatValueText(entryValue)}
                onChange={(event) => updateValue(index, event.target.value)}
                aria-label={`${label} value ${index + 1}`}
                placeholder="value 或 $expression"
                className={`${fieldInputClass} font-mono text-xs`}
              />
              <button
                type="button"
                onClick={() => remove(index)}
                className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                删除
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export function PrincipalSetEditor({
  title,
  principalSet,
  onChange,
  hint,
}: {
  title: string;
  principalSet: PrincipalSetDefinition | undefined;
  onChange: (next: PrincipalSetDefinition) => void;
  hint?: string;
}) {
  const current = principalSet ?? {};

  return (
    <div className="rounded-xl border border-ink/10 bg-white p-4">
      <div className="flex items-center gap-2">
        <h4 className="text-sm font-semibold">{title}</h4>
        {!principalSet ? <Badge tone="neutral">未设置</Badge> : null}
      </div>
      {hint ? <p className="mt-1 text-xs leading-5 text-ink/40">{hint}</p> : null}
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        {PRINCIPAL_FIELDS.map((field) => (
          <TextField
            key={field}
            label={`${field[0].toUpperCase()}${field.slice(1)}`}
            value={(current[field] ?? []).join(", ")}
            onChange={(text) =>
              onChange({
                ...current,
                [field]: splitCsv(text),
              })
            }
            placeholder="逗号分隔"
            hint="多个值用逗号分隔。"
          />
        ))}
      </div>
    </div>
  );
}

export function splitCsv(value: string): string[] {
  return [...new Set(value.split(",").map((item) => item.trim()).filter(Boolean))];
}

export function parseValueText(text: string): unknown {
  if (text.trim() === "") {
    return "";
  }
  if (text.startsWith("$")) {
    return text;
  }
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export function formatValueText(value: unknown): string {
  if (typeof value === "string") {
    return value;
  }
  if (value === undefined) {
    return "";
  }
  return JSON.stringify(value) ?? "";
}
