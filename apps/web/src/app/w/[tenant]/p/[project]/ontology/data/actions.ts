"use server";

import { revalidatePath } from "next/cache";

import {
  archiveObjectEntry,
  createObjectEntry,
  isApiError,
  restoreObjectEntry,
  updateObjectEntry,
} from "@/lib/api";
import type { ObjectEntry } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

export type ObjectEntryIssue = {
  path?: string;
  code?: string;
  message?: string;
  [key: string]: unknown;
};

export type ObjectMutationResult =
  | {
      ok: true;
      object: ObjectEntry;
    }
  | {
      ok: false;
      code: string;
      message: string;
      details: ObjectEntryIssue[];
      requestId?: string;
      conflictRevision?: number;
    };

type ActionContext = {
  tenant: string;
  project: string;
  objectType: string;
};

export async function createObjectEntryAction(
  input: ActionContext & {
    data: Record<string, unknown>;
    idempotencyKey: string;
  },
): Promise<ObjectMutationResult> {
  return mutate(input, async (projectId, basePath) => {
    const object = await createObjectEntry(
      projectId,
      input.objectType,
      input.data,
      input.idempotencyKey,
    );
    revalidatePath(`${basePath}/data/${encodeURIComponent(input.objectType)}`, "page");
    revalidateObjectPath(basePath, input.objectType, object.primaryKey);
    return object;
  });
}

export async function updateObjectEntryAction(
  input: ActionContext & {
    primaryKey: string;
    data: Record<string, unknown>;
    revision: number;
    idempotencyKey: string;
  },
): Promise<ObjectMutationResult> {
  return mutate(input, async (projectId, basePath) => {
    const object = await updateObjectEntry(
      projectId,
      input.objectType,
      input.primaryKey,
      input.data,
      input.revision,
      input.idempotencyKey,
    );
    revalidatePath(`${basePath}/data/${encodeURIComponent(input.objectType)}`, "page");
    revalidateObjectPath(basePath, input.objectType, object.primaryKey);
    return object;
  });
}

export async function archiveObjectEntryAction(
  input: ActionContext & {
    primaryKey: string;
    revision: number;
    idempotencyKey: string;
  },
): Promise<ObjectMutationResult> {
  return mutate(input, async (projectId, basePath) => {
    const object = await archiveObjectEntry(
      projectId,
      input.objectType,
      input.primaryKey,
      input.revision,
      input.idempotencyKey,
    );
    revalidatePath(`${basePath}/data/${encodeURIComponent(input.objectType)}`, "page");
    revalidateObjectPath(basePath, input.objectType, input.primaryKey);
    return object;
  });
}

export async function restoreObjectEntryAction(
  input: ActionContext & {
    primaryKey: string;
    revision: number;
    idempotencyKey: string;
  },
): Promise<ObjectMutationResult> {
  return mutate(input, async (projectId, basePath) => {
    const object = await restoreObjectEntry(
      projectId,
      input.objectType,
      input.primaryKey,
      input.revision,
      input.idempotencyKey,
    );
    revalidatePath(`${basePath}/data/${encodeURIComponent(input.objectType)}`, "page");
    revalidateObjectPath(basePath, input.objectType, object.primaryKey);
    return object;
  });
}

async function mutate(
  input: ActionContext,
  run: (projectId: string, basePath: string) => Promise<ObjectEntry>,
): Promise<ObjectMutationResult> {
  const context = await getDevContext(input.tenant, input.project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  try {
    return { ok: true, object: await run(context.project.id, basePath) };
  } catch (error) {
    if (isApiError(error)) {
      const details = error.details as ObjectEntryIssue[];
      return {
        ok: false,
        code: error.code,
        message: error.message,
        details,
        requestId: error.requestId,
        conflictRevision: findConflictRevision(details),
      };
    }
    return {
      ok: false,
      code: "UNEXPECTED_ERROR",
      message: error instanceof Error ? error.message : "对象写入失败",
      details: [],
    };
  }
}

function revalidateObjectPath(
  basePath: string,
  objectType: string,
  primaryKey: string,
): void {
  revalidatePath(
    `${basePath}/data/${encodeURIComponent(objectType)}/${encodeURIComponent(primaryKey)}`,
    "page",
  );
}

function findConflictRevision(details: ObjectEntryIssue[]): number | undefined {
  for (const detail of details) {
    const revision = detail.actualRevision;
    if (typeof revision === "number") {
      return revision;
    }
  }
  return undefined;
}
