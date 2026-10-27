"use server";

import { revalidatePath } from "next/cache";

import { isApiError, rollbackVersion } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import type {
  RollbackVersionRequest,
  RollbackVersionResult,
} from "@/lib/ontology-versions";

export async function rollbackVersionAction(
  request: RollbackVersionRequest,
): Promise<RollbackVersionResult> {
  try {
    const context = await getDevContext(request.tenant, request.project);
    const draft = await rollbackVersion(
      context.project.id,
      request.version,
      request.revision,
    );
    revalidatePath(ontologyBasePath(context.tenant.slug, context.project.slug), "layout");
    return {
      ok: true,
      message: `已回滚到 v${request.version}；draft v${draft.version} · revision ${draft.revision}`,
      revision: draft.revision,
      version: draft.version,
    };
  } catch (error) {
    if (isApiError(error)) {
      return {
        ok: false,
        code: error.code,
        message:
          error.code === "VERSION_CONFLICT"
            ? "草稿已被其他操作更新，请刷新版本页后再回滚。"
            : error.code === "INVALID_VERSION_STATE"
              ? "只能回滚到已发布版本。"
              : error.message,
        requestId: error.requestId,
        conflict: error.code === "VERSION_CONFLICT",
      };
    }
    return {
      ok: false,
      code: "UNEXPECTED_ERROR",
      message: error instanceof Error ? error.message : "回滚失败，请重试。",
    };
  }
}
