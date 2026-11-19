"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";
import type { ObjectTypeIndex } from "@/lib/api";
import {
  createCsvImport,
  previewCsvImport,
  type ImportIssue,
  type ImportMode,
  type ImportPreview,
} from "@/lib/imports";

type ImportWizardProps = {
  projectId: string;
  basePath: string;
  objectTypes: ObjectTypeIndex[];
};

const inputClass =
  "w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20";
const buttonClass =
  "rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/90 disabled:cursor-not-allowed disabled:opacity-40";
const secondaryButtonClass =
  "rounded-lg border border-ink/15 bg-white px-4 py-2 text-sm font-semibold text-ink transition hover:bg-ink/5 disabled:opacity-40";

function cellText(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "—";
  }
  if (typeof value === "object") {
    return JSON.stringify(value);
  }
  return String(value);
}

function issueList(issues: ImportIssue[]): string {
  return issues.map((issue) => `${issue.code}: ${issue.message}`).join("；");
}

/**
 * CSV import wizard (P0-2): object type + file → mapping → 10-row preview →
 * insert/upsert → async job. All uploads go through the BFF proxy.
 */
export function ImportWizard({ projectId, basePath, objectTypes }: ImportWizardProps) {
  const router = useRouter();
  const [objectType, setObjectType] = useState(objectTypes[0]?.apiName ?? "");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [mode, setMode] = useState<ImportMode>("insert");
  const [materializeLinks, setMaterializeLinks] = useState(false);
  const [busy, setBusy] = useState<"preview" | "create" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorDetails, setErrorDetails] = useState<unknown[]>([]);

  const selectedType = objectTypes.find((item) => item.apiName === objectType);
  const properties = useMemo(
    () => (selectedType?.config.properties ?? []).filter((property) => property.apiName),
    [selectedType],
  );

  const rowIssueCount = preview
    ? preview.rows.filter((row) => row.issues.length > 0).length
    : 0;
  const mappedCount = Object.keys(mapping).length;

  function resetPreview() {
    setPreview(null);
    setMapping({});
    setError(null);
    setErrorDetails([]);
  }

  async function runPreview(useMapping: boolean) {
    if (!file) {
      setError("请先选择 CSV 文件。");
      return;
    }
    if (!objectType) {
      setError("请选择对象类型。");
      return;
    }
    setBusy("preview");
    setError(null);
    setErrorDetails([]);
    const result = await previewCsvImport(
      projectId,
      file,
      objectType,
      useMapping ? mapping : undefined,
    );
    setBusy(null);
    if (!result.ok) {
      setError(`${result.code}: ${result.message}`);
      setErrorDetails(result.details);
      return;
    }
    setPreview(result.data);
    setMapping(result.data.mapping);
  }

  async function submit() {
    if (!file || !preview) {
      setError("请先解析并预览 CSV。");
      return;
    }
    if (Object.keys(mapping).length === 0) {
      setError("至少需要映射一列到属性。");
      return;
    }
    setBusy("create");
    setError(null);
    setErrorDetails([]);
    const result = await createCsvImport(projectId, {
      file,
      objectType,
      mapping,
      mode,
      materializeLinks,
    });
    setBusy(null);
    if (!result.ok) {
      setError(`${result.code}: ${result.message}`);
      setErrorDetails(result.details);
      return;
    }
    router.push(`${basePath}/imports/${result.data.id}`);
  }

  return (
    <div className="space-y-6">
      <Panel>
        <div className="grid gap-4 md:grid-cols-[1.2fr_1fr_auto] md:items-end">
          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
              对象类型
            </span>
            <select
              className={inputClass}
              value={objectType}
              onChange={(event) => {
                setObjectType(event.target.value);
                resetPreview();
              }}
            >
              {objectTypes.map((item) => (
                <option key={item.apiName} value={item.apiName}>
                  {item.config.displayName ?? item.apiName}（{item.apiName}）
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-1.5 text-sm">
            <span className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
              CSV 文件
            </span>
            <input
              type="file"
              accept=".csv,text/csv"
              className="w-full rounded-lg border border-ink/15 bg-white px-3 py-1.5 text-sm file:mr-3 file:rounded-md file:border-0 file:bg-ink/5 file:px-3 file:py-1.5 file:text-xs file:font-semibold"
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                resetPreview();
              }}
            />
            {file ? (
              <span className="text-xs text-ink/45">
                {file.name} · {(file.size / 1024).toFixed(1)} KB
              </span>
            ) : (
              <span className="text-xs text-ink/40">UTF-8 CSV，首行为列名。</span>
            )}
          </label>

          <button
            type="button"
            className={buttonClass}
            disabled={!file || !objectType || busy !== null}
            onClick={() => runPreview(false)}
          >
            {busy === "preview" ? "解析中…" : preview ? "重新解析" : "解析并预览"}
          </button>
        </div>

        {selectedType ? (
          <p className="mt-4 text-xs text-ink/45">
            目标类型 {selectedType.apiName} · 主键{" "}
            <span className="font-mono">{selectedType.primaryKey}</span> · 标题键{" "}
            <span className="font-mono">{selectedType.titleKey}</span> ·{" "}
            {properties.length} 个可映射属性
          </p>
        ) : null}
      </Panel>

      {error ? (
        <Panel className="border-rose-200 bg-rose-50/70">
          <p className="font-mono text-sm text-rose-700">{error}</p>
          {errorDetails.length > 0 ? (
            <ul className="mt-3 space-y-1 text-xs text-rose-700/90">
              {errorDetails.map((detail, index) => (
                <li key={index} className="font-mono">
                  {typeof detail === "object" && detail !== null
                    ? Object.entries(detail as Record<string, unknown>)
                        .filter(([, value]) => value !== null && value !== undefined)
                        .map(([key, value]) => `${key}=${String(value)}`)
                        .join(" · ")
                    : String(detail)}
                </li>
              ))}
            </ul>
          ) : null}
        </Panel>
      ) : null}

      {preview ? (
        <>
          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold">字段映射</h2>
                <p className="mt-1 text-sm text-ink/55">
                  共 {preview.totalRows} 行 · {preview.columns.length} 列 · 已映射{" "}
                  {mappedCount} 列
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={secondaryButtonClass}
                  onClick={() => setMapping(preview.suggestedMapping)}
                >
                  使用建议映射
                </button>
                <button
                  type="button"
                  className={secondaryButtonClass}
                  disabled={busy !== null}
                  onClick={() => runPreview(true)}
                >
                  {busy === "preview" ? "校验中…" : "应用映射并重新校验"}
                </button>
              </div>
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm">
                <thead>
                  <tr className="border-b border-ink/10 text-left text-xs uppercase tracking-[0.14em] text-ink/40">
                    <th className="pb-2 pr-3 font-medium">CSV 列</th>
                    <th className="pb-2 pr-3 font-medium">首行示例</th>
                    <th className="pb-2 font-medium">映射到属性</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.columns.map((column) => {
                    const propertyName = mapping[column] ?? "";
                    const sample = propertyName
                      ? cellText(preview.rows[0]?.values[propertyName])
                      : "—";
                    return (
                      <tr key={column} className="border-b border-ink/5 last:border-0">
                        <td className="py-2.5 pr-3 font-mono text-xs">{column}</td>
                        <td className="max-w-[16rem] truncate py-2.5 pr-3 text-xs text-ink/55">
                          {sample}
                        </td>
                        <td className="py-2.5">
                          <select
                            className="w-full max-w-sm rounded-lg border border-ink/15 bg-white px-2.5 py-1.5 text-xs"
                            value={propertyName}
                            onChange={(event) => {
                              const value = event.target.value;
                              setMapping((previous) => {
                                const next = { ...previous };
                                if (value) {
                                  next[column] = value;
                                } else {
                                  delete next[column];
                                }
                                return next;
                              });
                            }}
                          >
                            <option value="">— 忽略此列 —</option>
                            {properties.map((property) => (
                              <option key={property.apiName} value={property.apiName}>
                                {property.displayName ?? property.apiName}
                                {property.required ? " *" : ""}（{property.apiName}）
                              </option>
                            ))}
                          </select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>

          <Panel>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-semibold">预览（前 {preview.rows.length} 行）</h2>
                <p className="mt-1 text-sm text-ink/55">
                  校验使用与真实导入相同的规则；单元格标红表示该行存在字段问题。
                </p>
              </div>
              <Badge tone={rowIssueCount > 0 ? "danger" : "success"}>
                {rowIssueCount > 0 ? `${rowIssueCount} 行有问题` : "预览无问题"}
              </Badge>
            </div>

            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[48rem] text-xs">
                <thead>
                  <tr className="border-b border-ink/10 text-left uppercase tracking-[0.12em] text-ink/40">
                    <th className="pb-2 pr-3 font-medium">行</th>
                    {preview.columns.map((column) => (
                      <th key={column} className="whitespace-nowrap pb-2 pr-3 font-medium">
                        {column}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.map((row) => {
                    const hasIssues = row.issues.length > 0;
                    return (
                      <tr
                        key={row.rowNumber}
                        className={`border-b border-ink/5 last:border-0 ${
                          hasIssues ? "bg-rose-50/40" : ""
                        }`}
                      >
                        <td className="py-2 pr-3 font-mono text-ink/45">
                          {row.lineNumber}
                        </td>
                        {preview.columns.map((column) => {
                          const propertyName = mapping[column] ?? "";
                          const cellIssues = row.issues.filter(
                            (issue) =>
                              issue.column === column ||
                              (propertyName !== "" && issue.property === propertyName),
                          );
                          return (
                            <td
                              key={column}
                              title={cellIssues.length > 0 ? issueList(cellIssues) : undefined}
                              className={`max-w-[14rem] truncate py-2 pr-3 ${
                                cellIssues.length > 0
                                  ? "font-medium text-rose-700"
                                  : "text-ink/65"
                              }`}
                            >
                              {propertyName
                                ? cellText(row.values[propertyName])
                                : "—"}
                            </td>
                          );
                        })}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {preview.rows.some((row) => row.issues.length > 0) ? (
              <div className="mt-4 space-y-1 rounded-xl border border-rose-200 bg-rose-50/60 p-3 text-xs text-rose-700">
                {preview.rows
                  .filter((row) => row.issues.length > 0)
                  .map((row) => (
                    <p key={row.rowNumber}>
                      第 {row.lineNumber} 行：{issueList(row.issues)}
                    </p>
                  ))}
              </div>
            ) : null}
          </Panel>

          <Panel>
            <div className="grid gap-5 md:grid-cols-[1fr_1fr_auto] md:items-end">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                  写入模式
                </p>
                <div className="mt-2 flex flex-wrap gap-4 text-sm">
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="import-mode"
                      checked={mode === "insert"}
                      onChange={() => setMode("insert")}
                    />
                    insert（主键冲突即失败）
                  </label>
                  <label className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="import-mode"
                      checked={mode === "upsert"}
                      onChange={() => setMode("upsert")}
                    />
                    upsert（存在则更新）
                  </label>
                </div>
              </div>

              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={materializeLinks}
                  onChange={(event) => setMaterializeLinks(event.target.checked)}
                />
                <span>
                  物化关系
                  <span className="block text-xs text-ink/45">
                    把映射为 objectRef 的列写成对象链接。
                  </span>
                </span>
              </label>

              <button
                type="button"
                className={buttonClass}
                disabled={busy !== null || mappedCount === 0}
                onClick={submit}
              >
                {busy === "create" ? "提交中…" : "开始导入"}
              </button>
            </div>
            <p className="mt-4 text-xs text-ink/45">
              导入在后台异步执行；提交后可查看进度、逐行错误并下载错误 CSV。
            </p>
          </Panel>
        </>
      ) : null}
    </div>
  );
}
