"use server";

import { revalidatePath } from "next/cache";

import {
  createConnection,
  createDataset,
  createObjectMapping,
  isApiError,
  previewObjectMapping,
  profileDataset,
  syncObjectMapping,
  testConnection,
  updateObjectMapping,
  validateObjectMapping,
} from "@/lib/api";
import type {
  Connection,
  ConnectionInput,
  Dataset,
  DatasetInput,
  MappingPreview,
  MappingValidation,
  ObjectMapping,
  ObjectMappingInput,
  SyncRun,
} from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";
import type { ActionResult } from "@/lib/integrations";

type Context = { tenant: string; project: string };

export async function createConnectionAction(
  input: Context & ConnectionInput,
): Promise<ActionResult<Connection>> {
  return run(input, async (projectId, basePath) => {
    const connection = await createConnection(projectId, {
      name: input.name,
      type: input.type,
      config: input.config,
      secretRef: input.secretRef ?? null,
    });
    revalidatePath(`${basePath}/integrations`, "page");
    return connection;
  });
}

export async function testConnectionAction(
  input: Context & { connectionId: string },
): Promise<ActionResult<Connection>> {
  return run(input, async (projectId, basePath) => {
    const connection = await testConnection(projectId, input.connectionId);
    revalidatePath(`${basePath}/integrations`, "page");
    return connection;
  });
}

export async function createDatasetAction(
  input: Context & DatasetInput,
): Promise<ActionResult<Dataset>> {
  return run(input, async (projectId, basePath) => {
    const dataset = await createDataset(projectId, {
      connectionId: input.connectionId,
      name: input.name,
      kind: input.kind,
      physicalRef: input.physicalRef,
      config: input.config,
    });
    revalidatePath(`${basePath}/integrations`, "page");
    return dataset;
  });
}

export async function profileDatasetAction(
  input: Context & { datasetId: string },
): Promise<ActionResult<Dataset>> {
  return run(input, async (projectId, basePath) => {
    const dataset = await profileDataset(projectId, input.datasetId);
    revalidatePath(`${basePath}/integrations`, "page");
    return dataset;
  });
}

export async function saveMappingAction(
  input: Context & { mappingId?: string; mapping: ObjectMappingInput },
): Promise<ActionResult<ObjectMapping>> {
  return run(input, async (projectId, basePath) => {
    const mapping = input.mappingId
      ? await updateObjectMapping(projectId, input.mappingId, input.mapping)
      : await createObjectMapping(projectId, input.mapping);
    revalidatePath(`${basePath}/integrations`, "page");
    return mapping;
  });
}

export async function validateMappingAction(
  input: Context & { mappingId: string },
): Promise<ActionResult<MappingValidation>> {
  return run(input, async (projectId) => {
    return validateObjectMapping(projectId, input.mappingId);
  });
}

export async function previewMappingAction(
  input: Context & { mappingId: string; limit?: number },
): Promise<ActionResult<MappingPreview>> {
  return run(input, async (projectId) => {
    return previewObjectMapping(projectId, input.mappingId, input.limit ?? 5);
  });
}

export async function syncMappingAction(
  input: Context & { mappingId: string; mode: "full" | "incremental" },
): Promise<ActionResult<SyncRun>> {
  return run(input, async (projectId, basePath) => {
    const result = await syncObjectMapping(projectId, input.mappingId, input.mode);
    revalidatePath(`${basePath}/integrations`, "page");
    revalidatePath(`${basePath}/integrations/runs/${result.id}`, "page");
    return result;
  });
}

async function run<T>(
  input: Context,
  action: (projectId: string, basePath: string) => Promise<T>,
): Promise<ActionResult<T>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    return { ok: true, data: await action(context.project.id, basePath) };
  } catch (error) {
    if (isApiError(error)) {
      return {
        ok: false,
        code: error.code,
        message: error.message,
        details: error.details,
        requestId: error.requestId,
      };
    }
    return {
      ok: false,
      code: "UNEXPECTED_ERROR",
      message: error instanceof Error ? error.message : "集成操作失败",
      details: [],
    };
  }
}
