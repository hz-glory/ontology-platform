"use server";

import { revalidatePath } from "next/cache";

import {
  diffDraft,
  discardDraft,
  fetchDraft,
  fetchVersion,
  fetchVersions,
  importDraft,
  isApiError,
  publishDraft,
  putDraft,
  validateDraft,
} from "@/lib/api";
import type { DraftVersion, ValidationIssue, ValidationResult } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import type {
  EditorActionResult,
  EditorIntent,
  EditorRequest,
  ReloadRequest,
} from "@/lib/ontology-editor";
import { parsePack, stringifyPack } from "@/lib/ontology-yaml";

type PersistSuccess = {
  ok: true;
  draft: DraftVersion;
  projectId: string;
  basePath: string;
  savedYaml: string;
};

type PersistFailure = {
  ok: false;
  result: EditorActionResult;
};

type PersistResult = PersistSuccess | PersistFailure;

export async function saveDraftAction(request: EditorRequest): Promise<EditorActionResult> {
  const persisted = await persistDraft(request, "save");
  if (!persisted.ok) {
    return persisted.result;
  }

  return {
    ok: true,
    intent: "save",
    message: `已保存 draft v${persisted.draft.version} · revision ${persisted.draft.revision}`,
    revision: persisted.draft.revision,
    version: persisted.draft.version,
    updatedAt: persisted.draft.updatedAt,
    savedYaml: request.yaml,
  };
}

export async function validateDraftAction(request: EditorRequest): Promise<EditorActionResult> {
  const persisted = await persistDraft(request, "validate");
  if (!persisted.ok) {
    return persisted.result;
  }

  try {
    const validation = await validateDraft(persisted.projectId);
    return {
      ok: true,
      intent: "validate",
      message: validation.ok
        ? `校验通过${validation.warnings.length > 0 ? `，${validation.warnings.length} 个警告` : ""}`
        : `校验发现 ${validation.errors.length} 个错误`,
      revision: persisted.draft.revision,
      version: persisted.draft.version,
      updatedAt: persisted.draft.updatedAt,
      savedYaml: request.yaml,
      validation,
    };
  } catch (error) {
    return errorResult("validate", error, {
      revision: persisted.draft.revision,
      version: persisted.draft.version,
      updatedAt: persisted.draft.updatedAt,
      savedYaml: request.yaml,
    });
  }
}

export async function diffDraftAction(request: EditorRequest): Promise<EditorActionResult> {
  const persisted = await persistDraft(request, "diff");
  if (!persisted.ok) {
    return persisted.result;
  }

  try {
    const diff = await diffDraft(persisted.projectId);
    return {
      ok: true,
      intent: "diff",
      message:
        diff.summary.total === 0
          ? "当前 draft 与最新 published 版本没有差异"
          : `Diff：新增 ${diff.summary.added} · 删除 ${diff.summary.removed} · 变更 ${diff.summary.changed}`,
      revision: persisted.draft.revision,
      version: persisted.draft.version,
      updatedAt: persisted.draft.updatedAt,
      savedYaml: request.yaml,
      diff,
    };
  } catch (error) {
    return errorResult("diff", error, {
      revision: persisted.draft.revision,
      version: persisted.draft.version,
      updatedAt: persisted.draft.updatedAt,
      savedYaml: request.yaml,
    });
  }
}

export async function publishDraftAction(request: EditorRequest): Promise<EditorActionResult> {
  const persisted = await persistDraft(request, "publish");
  if (!persisted.ok) {
    return persisted.result;
  }

  try {
    const result = await publishDraft(persisted.projectId, persisted.draft.revision);
    const yaml = stringifyPack(result.draft.schema);
    revalidatePath(persisted.basePath, "layout");
    return {
      ok: true,
      intent: "publish",
      message: `已发布 v${result.published.version}；当前 draft v${result.draft.version} · revision ${result.draft.revision}`,
      revision: result.draft.revision,
      version: result.draft.version,
      updatedAt: result.draft.updatedAt,
      yaml,
      savedYaml: yaml,
      validation: result.validation,
      diff: result.diff,
      publishedVersion: result.published.version,
    };
  } catch (error) {
    revalidatePath(persisted.basePath, "layout");
    const validation = isApiError(error)
      ? validationFromDetails(error.details)
      : undefined;
    const message = isApiError(error, "ONTOLOGY_INVALID")
      ? `发布前校验失败：${validation?.errors.length ?? 0} 个错误`
      : undefined;
    return errorResult(
      "publish",
      error,
      {
        revision: persisted.draft.revision,
        version: persisted.draft.version,
        updatedAt: persisted.draft.updatedAt,
        savedYaml: request.yaml,
        validation,
      },
      message,
    );
  }
}

export async function discardDraftAction(request: EditorRequest): Promise<EditorActionResult> {
  let context;
  let basePath: string;
  try {
    context = await getDevContext(request.tenant, request.project);
    basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  } catch (error) {
    return errorResult("discard", error);
  }

  try {
    await discardDraft(context.project.id, request.revision);
  } catch (error) {
    return errorResult("discard", error);
  }

  revalidatePath(basePath, "layout");

  let versions;
  try {
    versions = await fetchVersions(context.project.id);
  } catch (error) {
    return errorResult(
      "discard",
      error,
      { emptyDraft: true },
      "草稿已丢弃，但读取版本历史失败，无法自动重建草稿。",
    );
  }

  const published = versions.versions.find((version) => version.status === "published");
  if (!published) {
    return {
      ok: true,
      intent: "discard",
      message: "草稿已丢弃；当前项目没有 published 版本可用于重建草稿。",
      emptyDraft: true,
    };
  }

  try {
    const version = await fetchVersion(context.project.id, published.version);
    const draft = await importDraft(context.project.id, version.schema);
    const yaml = stringifyPack(draft.schema);
    revalidatePath(basePath, "layout");
    return {
      ok: true,
      intent: "discard",
      message: `已重置为 published v${published.version}；当前 draft v${draft.version} · revision ${draft.revision}`,
      revision: draft.revision,
      version: draft.version,
      updatedAt: draft.updatedAt,
      yaml,
      savedYaml: yaml,
      publishedVersion: published.version,
    };
  } catch (error) {
    return errorResult(
      "discard",
      error,
      { emptyDraft: true },
      "草稿已丢弃，但从 published 重建草稿失败。",
    );
  }
}

export async function reloadDraftAction(request: ReloadRequest): Promise<EditorActionResult> {
  let context;
  try {
    context = await getDevContext(request.tenant, request.project);
  } catch (error) {
    return errorResult("reload", error);
  }

  try {
    const draft = await fetchDraft(context.project.id);
    const yaml = stringifyPack(draft.schema);
    return {
      ok: true,
      intent: "reload",
      message: `已重新加载 draft v${draft.version} · revision ${draft.revision}`,
      revision: draft.revision,
      version: draft.version,
      updatedAt: draft.updatedAt,
      yaml,
      savedYaml: yaml,
    };
  } catch (error) {
    if (isApiError(error, "DRAFT_NOT_FOUND")) {
      return errorResult(
        "reload",
        error,
        { emptyDraft: true },
        "项目当前没有 draft；请从 published 版本重建或重新安装模板。",
      );
    }
    return errorResult("reload", error);
  }
}

async function persistDraft(
  request: EditorRequest,
  intent: "save" | "validate" | "diff" | "publish",
): Promise<PersistResult> {
  const parsed = parsePack(request.yaml);
  if (!parsed.ok) {
    const location =
      parsed.line !== undefined
        ? `（第 ${parsed.line} 行${parsed.column !== undefined ? `，第 ${parsed.column} 列` : ""}）`
        : "";
    return {
      ok: false,
      result: {
        ok: false,
        intent,
        code: "YAML_INVALID",
        message: `YAML 语法错误${location}：${parsed.message}`,
      },
    };
  }

  let context;
  let basePath: string;
  try {
    context = await getDevContext(request.tenant, request.project);
    basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  } catch (error) {
    return { ok: false, result: errorResult(intent, error) };
  }

  try {
    const draft = await putDraft(context.project.id, request.revision, parsed.pack);
    revalidatePath(basePath, "layout");
    return {
      ok: true,
      draft,
      projectId: context.project.id,
      basePath,
      savedYaml: request.yaml,
    };
  } catch (error) {
    return { ok: false, result: errorResult(intent, error) };
  }
}

function errorResult(
  intent: EditorIntent,
  error: unknown,
  extra: Partial<EditorActionResult> = {},
  message?: string,
): EditorActionResult {
  if (isApiError(error)) {
    return {
      ok: false,
      intent,
      code: error.code,
      message:
        message ??
        (error.code === "VERSION_CONFLICT"
          ? "草稿已被其他操作更新，请重新加载后再提交。"
          : error.message),
      requestId: error.requestId,
      details: error.details,
      status: error.status,
      conflict: error.code === "VERSION_CONFLICT",
      ...extra,
    };
  }

  return {
    ok: false,
    intent,
    code: "UNEXPECTED_ERROR",
    message: message ?? (error instanceof Error ? error.message : "未知错误"),
    ...extra,
  };
}

function validationFromDetails(details: unknown[]): ValidationResult | undefined {
  const errors = details.filter(isValidationIssue);
  if (errors.length === 0) {
    return undefined;
  }
  return { ok: false, errors, warnings: [] };
}

function isValidationIssue(value: unknown): value is ValidationIssue {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { code?: unknown }).code === "string" &&
    typeof (value as { message?: unknown }).message === "string"
  );
}
