/**
 * CSV import contracts and client helpers (P0-2).
 *
 * The preview/create endpoints are multipart; calls go through the
 * ``/api/backend`` proxy so the bearer stays in the httpOnly cookie.
 */

import { backendDownloadHref } from "@/lib/downloads";

export type ImportIssue = {
  code: string;
  message: string;
  column: string | null;
  property: string | null;
};

export type ImportPreviewRow = {
  rowNumber: number;
  lineNumber: number;
  values: Record<string, unknown>;
  issues: ImportIssue[];
};

export type ImportPreview = {
  columns: string[];
  totalRows: number;
  mapping: Record<string, string>;
  suggestedMapping: Record<string, string>;
  rows: ImportPreviewRow[];
};

export type ImportRowError = {
  id: string;
  rowNumber: number;
  lineNumber: number | null;
  column: string | null;
  property: string | null;
  code: string;
  message: string;
  rawValue: string | null;
  createdAt: string;
};

export type ImportJob = {
  id: string;
  projectId: string;
  objectType: string;
  status: string;
  mode: string;
  filename: string;
  fileSize: number;
  rowCount: number;
  mapping: Record<string, string>;
  options: Record<string, unknown>;
  stats: Record<string, unknown>;
  error: string | null;
  requestedBy: string | null;
  cancelRequestedAt: string | null;
  startedAt: string | null;
  finishedAt: string | null;
  expiresAt: string;
  filePurgedAt: string | null;
  createdAt: string;
  updatedAt: string;
  errors: ImportRowError[];
  errorCount: number;
};

export type ImportJobList = {
  items: ImportJob[];
  total: number;
  limit: number;
  offset: number;
};

export type ImportMode = "insert" | "upsert";

export const IMPORT_TERMINAL_STATUSES = new Set([
  "succeeded",
  "partial",
  "failed",
  "cancelled",
]);

export const IMPORT_STATUS_FILTERS = [
  { value: "", label: "全部" },
  { value: "queued", label: "排队中" },
  { value: "running", label: "执行中" },
  { value: "succeeded", label: "成功" },
  { value: "partial", label: "部分成功" },
  { value: "failed", label: "失败" },
  { value: "cancelled", label: "已取消" },
];

type Failure = { ok: false; code: string; message: string; details: unknown[] };
export type ImportResult<T> = { ok: true; data: T } | Failure;

async function parseResult<T>(response: Response): Promise<ImportResult<T>> {
  if (response.ok) {
    return { ok: true, data: (await response.json()) as T };
  }
  let code = "HTTP_ERROR";
  let message = `请求失败（HTTP ${response.status}）`;
  let details: unknown[] = [];
  try {
    const payload = (await response.json()) as {
      error?: { code?: string; message?: string; details?: unknown[] };
    };
    if (payload.error?.code) {
      code = payload.error.code;
      message = payload.error.message ?? message;
      details = payload.error.details ?? [];
    }
  } catch {
    // keep defaults
  }
  return { ok: false, code, message, details };
}

function previewForm(
  file: File,
  objectType: string,
  mapping?: Record<string, string>,
): FormData {
  const form = new FormData();
  form.set("file", file);
  form.set("objectType", objectType);
  if (mapping && Object.keys(mapping).length > 0) {
    form.set("mapping", JSON.stringify(mapping));
  }
  return form;
}

export async function previewCsvImport(
  projectId: string,
  file: File,
  objectType: string,
  mapping?: Record<string, string>,
): Promise<ImportResult<ImportPreview>> {
  const response = await fetch(
    `/api/backend/v1/projects/${encodeURIComponent(projectId)}/imports/preview`,
    { method: "POST", body: previewForm(file, objectType, mapping) },
  );
  return parseResult<ImportPreview>(response);
}

export async function createCsvImport(
  projectId: string,
  options: {
    file: File;
    objectType: string;
    mapping: Record<string, string>;
    mode: ImportMode;
    materializeLinks: boolean;
  },
): Promise<ImportResult<ImportJob>> {
  const form = previewForm(options.file, options.objectType, options.mapping);
  form.set("mode", options.mode);
  form.set("materializeLinks", options.materializeLinks ? "true" : "false");
  const response = await fetch(
    `/api/backend/v1/projects/${encodeURIComponent(projectId)}/imports`,
    { method: "POST", body: form },
  );
  return parseResult<ImportJob>(response);
}

export async function cancelCsvImport(
  projectId: string,
  importId: string,
): Promise<ImportResult<ImportJob>> {
  const response = await fetch(
    `/api/backend/v1/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(
      importId,
    )}/cancel`,
    { method: "POST" },
  );
  return parseResult<ImportJob>(response);
}

export function importErrorsHref(projectId: string, importId: string): string {
  return backendDownloadHref(
    `/v1/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(
      importId,
    )}/errors.csv`,
  );
}

export function importProgress(job: ImportJob): {
  processed: number;
  total: number;
  percent: number;
  created: number;
  updated: number;
  failed: number;
} {
  const processed = numberStat(job.stats, "processedRows");
  const total = numberStat(job.stats, "totalRows") || job.rowCount;
  const created = numberStat(job.stats, "created");
  const updated = numberStat(job.stats, "updated");
  const failed = numberStat(job.stats, "failed");
  const percent = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
  return { processed, total, percent, created, updated, failed };
}

export function numberStat(stats: Record<string, unknown>, key: string): number {
  const value = stats[key];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}
