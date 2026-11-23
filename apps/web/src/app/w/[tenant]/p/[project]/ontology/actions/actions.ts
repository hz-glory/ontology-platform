"use server";

import { randomUUID } from "node:crypto";

import { revalidatePath } from "next/cache";

import {
  approveExecution,
  compensateExecution,
  executeAction,
  executeActionBatch,
  isApiError,
  previewAction,
  rejectExecution,
  replayOutboxEvent,
} from "@/lib/api";
import type { ActionBatchResult, ActionExecution, ActionPreview, OutboxEvent } from "@/lib/api";
import type { ActionIssue, ActionRequestResult } from "@/lib/action-data";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

type ActionContext = {
  tenant: string;
  project: string;
  actionType: string;
};

export async function previewActionEntryAction(
  input: ActionContext & { parameters: Record<string, unknown> },
): Promise<ActionRequestResult<ActionPreview>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const preview = await previewAction(
      context.project.id,
      input.actionType,
      input.parameters,
    );
    return { ok: true, data: preview };
  } catch (error) {
    return failure(error);
  }
}

export async function executeActionEntryAction(
  input: ActionContext & {
    parameters: Record<string, unknown>;
    idempotencyKey: string;
  },
): Promise<ActionRequestResult<ActionExecution>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const execution = await executeAction(
      context.project.id,
      input.actionType,
      input.parameters,
      input.idempotencyKey,
    );
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions`);
    revalidatePath(`${basePath}/actions/executions/${execution.id}`);
    if (execution.target) {
      const objectPath = `${basePath}/data/${encodeURIComponent(
        execution.target.objectType,
      )}`;
      revalidatePath(objectPath);
      revalidatePath(`${objectPath}/${encodeURIComponent(execution.target.primaryKey)}`);
    }
    return { ok: true, data: execution };
  } catch (error) {
    return failure(error);
  }
}

export async function executeBatchActionEntryAction(
  input: ActionContext & {
    objectType: string;
    primaryKeys: string[];
    parameters: Record<string, unknown>;
    idempotencyKey: string;
  },
): Promise<ActionRequestResult<ActionBatchResult>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const result = await executeActionBatch(
      context.project.id,
      input.actionType,
      input.primaryKeys,
      input.parameters,
      input.idempotencyKey,
    );
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions`);
    revalidatePath(`${basePath}/data/${encodeURIComponent(input.objectType)}`);
    return { ok: true, data: result };
  } catch (error) {
    return failure(error);
  }
}

export async function compensateExecutionEntryAction(input: {
  tenant: string;
  project: string;
  executionId: string;
  reason?: string;
}): Promise<ActionRequestResult<ActionExecution>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const execution = await compensateExecution(
      context.project.id,
      input.executionId,
      input.reason,
      randomUUID(),
    );
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions`);
    revalidatePath(`${basePath}/actions/executions/${input.executionId}`);
    if (execution.target) {
      revalidatePath(`${basePath}/data/${encodeURIComponent(execution.target.objectType)}`);
    }
    return { ok: true, data: execution };
  } catch (error) {
    return failure(error);
  }
}

export async function replayExecutionOutboxEventAction(input: {
  tenant: string;
  project: string;
  executionId: string;
  eventId: string;
}): Promise<ActionRequestResult<OutboxEvent>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const event = await replayOutboxEvent(context.project.id, input.eventId);
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions/${input.executionId}`);
    return { ok: true, data: event };
  } catch (error) {
    return failure(error);
  }
}

export async function approveExecutionEntryAction(input: {
  tenant: string;
  project: string;
  executionId: string;
  comment?: string;
}): Promise<ActionRequestResult<ActionExecution>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const execution = await approveExecution(
      context.project.id,
      input.executionId,
      { comment: input.comment },
    );
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions/${input.executionId}`);
    revalidatePath(`${basePath}/actions/approvals`);
    return { ok: true, data: execution };
  } catch (error) {
    return failure(error);
  }
}

export async function rejectExecutionEntryAction(input: {
  tenant: string;
  project: string;
  executionId: string;
  comment?: string;
}): Promise<ActionRequestResult<ActionExecution>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const execution = await rejectExecution(
      context.project.id,
      input.executionId,
      { comment: input.comment },
    );
    const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
    revalidatePath(`${basePath}/actions/executions/${input.executionId}`);
    revalidatePath(`${basePath}/actions/approvals`);
    return { ok: true, data: execution };
  } catch (error) {
    return failure(error);
  }
}

function failure<T>(error: unknown): ActionRequestResult<T> {
  if (isApiError(error)) {
    return {
      ok: false,
      code: error.code,
      message: error.message,
      details: (error.details ?? []) as ActionIssue[],
      requestId: error.requestId,
    };
  }
  return {
    ok: false,
    code: "UNEXPECTED_ERROR",
    message: error instanceof Error ? error.message : "动作执行失败",
    details: [],
  };
}
