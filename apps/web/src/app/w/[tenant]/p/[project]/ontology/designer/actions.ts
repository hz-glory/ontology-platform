"use server";

import { revalidatePath } from "next/cache";

import {
  fetchDraft,
  isApiError,
  publishDraft,
  putDraft,
} from "@/lib/api";
import type { DraftVersion, ValidationIssue, ValidationResult } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import type {
  DesignerIntent,
  PackActionResult,
  PackRequest,
  ReloadPackRequest,
} from "@/lib/ontology-designer";

type SavedDraft = {
  draft: DraftVersion;
  projectId: string;
  basePath: string;
};

export async function savePackAction(request: PackRequest): Promise<PackActionResult> {
  const saved = await savePack(request, "save");
  if (!saved.ok) {
    return saved.result;
  }

  return {
    ok: true,
    intent: "save",
    message: `已保存 draft v${saved.draft.version} · revision ${saved.draft.revision}`,
    revision: saved.draft.revision,
    version: saved.draft.version,
    updatedAt: saved.draft.updatedAt,
    saved: true,
  };
}

export async function publishPackAction(request: PackRequest): Promise<PackActionResult> {
  const saved = await savePack(request, "publish");
  if (!saved.ok) {
    return saved.result;
  }

  try {
    const result = await publishDraft(saved.projectId, saved.draft.revision);
    revalidatePath(saved.basePath, "layout");
    return {
      ok: true,
      intent: "publish",
      message: `已发布 v${result.published.version}；当前 draft v${result.draft.version} · revision ${result.draft.revision}`,
      revision: result.draft.revision,
      version: result.draft.version,
      updatedAt: result.draft.updatedAt,
      pack: result.draft.schema,
      validation: result.validation,
      publishedVersion: result.published.version,
      saved: true,
    };
  } catch (error) {
    revalidatePath(saved.basePath, "layout");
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
        revision: saved.draft.revision,
        version: saved.draft.version,
        updatedAt: saved.draft.updatedAt,
        validation,
        saved: true,
      },
      message,
    );
  }
}

export async function reloadPackAction(request: ReloadPackRequest): Promise<PackActionResult> {
  let context;
  try {
    context = await getDevContext(request.tenant, request.project);
  } catch (error) {
    return errorResult("reload", error);
  }

  try {
    const draft = await fetchDraft(context.project.id);
    return {
      ok: true,
      intent: "reload",
      message: `已重新加载 draft v${draft.version} · revision ${draft.revision}`,
      revision: draft.revision,
      version: draft.version,
      updatedAt: draft.updatedAt,
      pack: draft.schema,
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

async function savePack(
  request: PackRequest,
  intent: "save" | "publish",
): Promise<{ ok: true; draft: DraftVersion; projectId: string; basePath: string } | { ok: false; result: PackActionResult }> {
  if (
    typeof request.pack !== "object" ||
    request.pack === null ||
    Array.isArray(request.pack)
  ) {
    return {
      ok: false,
      result: {
        ok: false,
        intent,
        code: "INVALID_PACK",
        message: "本体 pack 必须是 JSON object。",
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
    const draft = await putDraft(context.project.id, request.revision, request.pack);
    revalidatePath(basePath, "layout");
    return {
      ok: true,
      draft,
      projectId: context.project.id,
      basePath,
    };
  } catch (error) {
    return { ok: false, result: errorResult(intent, error) };
  }
}

function errorResult(
  intent: DesignerIntent,
  error: unknown,
  extra: Partial<PackActionResult> = {},
  message?: string,
): PackActionResult {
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
