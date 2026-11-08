"use server";

import {
  createAgentThread,
  fetchAgentThread,
  fetchAgentThreads,
  fetchAgentTurn,
  fetchCopilotModelConfig,
  sendAgentMessage,
} from "@/lib/copilot";
import type {
  CopilotModelConfig,
  CopilotThread,
  CopilotThreadDetail,
  CopilotThreadList,
  CopilotTurn,
} from "@/lib/copilot";
import type { ActionIssue, ActionRequestResult } from "@/lib/action-data";
import { ApiRequestError } from "@/lib/api";
import { getDevContext } from "@/lib/ontology";

type CopilotContext = { tenant: string; project: string };

/**
 * Server actions backing the Copilot dock. All calls run the project agent
 * through the governed runtime: tool calls stay inside the MCP tool registry
 * and high-risk actions surface as approval proposals instead of writes.
 */

export async function copilotBootstrapAction(
  input: CopilotContext,
): Promise<
  ActionRequestResult<{
    projectId: string;
    modelConfig: CopilotModelConfig | null;
    threads: CopilotThread[];
  }>
> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const [config, threads] = await Promise.all([
      fetchCopilotModelConfig(context.project.id).catch(() => null),
      fetchAgentThreads(context.project.id).then(
        (list: CopilotThreadList) => list.items,
      ),
    ]);
    return {
      ok: true,
      data: {
        projectId: context.project.id,
        modelConfig: config
          ? {
              provider: config.provider,
              model: config.model,
              enabled: config.enabled,
              configured: config.configured,
              secretConfigured: config.secretConfigured,
              maxSteps: config.maxSteps,
            }
          : null,
        threads,
      },
    };
  } catch (error) {
    return failure(error);
  }
}

export async function copilotNewThreadAction(
  input: CopilotContext,
): Promise<ActionRequestResult<CopilotThread>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const thread = await createAgentThread(context.project.id);
    return { ok: true, data: thread };
  } catch (error) {
    return failure(error);
  }
}

export async function copilotLoadThreadAction(
  input: CopilotContext & { threadId: string },
): Promise<ActionRequestResult<CopilotThreadDetail>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const detail = await fetchAgentThread(context.project.id, input.threadId);
    return { ok: true, data: detail };
  } catch (error) {
    return failure(error);
  }
}

export async function copilotSendMessageAction(
  input: CopilotContext & { threadId: string; content: string },
): Promise<ActionRequestResult<CopilotTurn>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const turn = await sendAgentMessage(context.project.id, input.threadId, input.content);
    return { ok: true, data: turn };
  } catch (error) {
    return failure(error);
  }
}

/**
 * Rebuild a finished streamed turn from persistence so the rendered chat is
 * identical to the synchronous turn path. `runId` comes from the SSE frames.
 */
export async function copilotLoadTurnAction(
  input: CopilotContext & { threadId: string; runId: string },
): Promise<ActionRequestResult<CopilotTurn>> {
  try {
    const context = await getDevContext(input.tenant, input.project);
    const turn = await fetchAgentTurn(context.project.id, input.threadId, input.runId);
    return { ok: true, data: turn };
  } catch (error) {
    return failure(error);
  }
}

function failure(error: unknown): Extract<ActionRequestResult<unknown>, { ok: false }> {
  if (error instanceof ApiRequestError) {
    const issues: ActionIssue[] = error.details
      .slice(0, 8)
      .map((detail): ActionIssue => {
        const record = typeof detail === "object" && detail !== null
          ? (detail as Record<string, unknown>)
          : {};
        return {
          path: typeof record.path === "string" ? record.path : undefined,
          code: typeof record.code === "string" ? record.code : undefined,
          message:
            typeof record.message === "string"
              ? record.message
              : typeof detail === "string"
                ? detail
                : undefined,
        };
      });
    return {
      ok: false,
      code: error.code,
      message: error.message,
      details: issues,
      requestId: error.requestId,
    };
  }
  return {
    ok: false,
    code: "COPILOT_ERROR",
    message: error instanceof Error ? error.message : "Copilot request failed",
    details: [],
  };
}
