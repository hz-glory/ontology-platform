import { apiBaseUrl, ApiRequestError } from "@/lib/api";

/**
 * Copilot (project agent) client types and fetchers.
 *
 * Shapes mirror `apps/api/odp_api/agent_schemas.py`: a turn returns the
 * thread, the run (with the tool trace), the user and assistant messages,
 * plus per-turn citations and approval proposals.
 */

export type CopilotModelConfig = {
  provider: string;
  model: string;
  enabled: boolean;
  configured: boolean;
  secretConfigured: boolean;
  maxSteps: number;
};

export type CopilotThread = {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
};

export type CopilotThreadList = {
  items: CopilotThread[];
};

export type CopilotMessage = {
  id: string;
  role: "user" | "tool" | "assistant";
  content: string | null;
  toolCalls: Array<{ id: string; name: string }>;
  citations: CopilotCitation[];
  createdAt: string;
};

export type CopilotCitation = {
  objectType: string;
  primaryKey: string;
  objectId?: string | null;
  title?: string | null;
  tool?: string | null;
  step?: number | null;
};

export type CopilotToolTrace = {
  step: number;
  tool: string;
  actionType: string | null;
  arguments: Record<string, unknown>;
  status: string;
  proposal: boolean;
  executionId: string | null;
  error: { code?: string; message?: string } | null;
  latencyMs: number;
  result: string;
  guardrail?: { code: string; rule: string; action: string } | null;
};

export type CopilotProposal = {
  executionId: string;
  actionType: string;
  tool: string;
  status: string;
  step: number;
  idempotencyKey: string | null;
};

export type CopilotRun = {
  id: string;
  threadId: string;
  status: string;
  provider: string;
  model: string;
  steps: number;
  toolCalls: CopilotToolTrace[];
  citations: CopilotCitation[];
  proposals: CopilotProposal[];
  error: { code?: string; message?: string } | null;
};

export type CopilotThreadDetail = {
  thread: CopilotThread;
  messages: CopilotMessage[];
};

export type CopilotTurn = {
  thread: CopilotThread;
  run: CopilotRun;
  userMessage: CopilotMessage;
  assistantMessage: CopilotMessage;
  citations: CopilotCitation[];
  proposals: CopilotProposal[];
};

type CopilotModelConfigResponse = CopilotModelConfig & {
  projectId: string;
};

export async function fetchCopilotModelConfig(
  projectId: string,
): Promise<CopilotModelConfigResponse> {
  return copilotRequest<CopilotModelConfigResponse>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/model-config`,
  );
}

export async function fetchAgentThreads(projectId: string): Promise<CopilotThreadList> {
  return copilotRequest<CopilotThreadList>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agent/threads`,
  );
}

export async function createAgentThread(
  projectId: string,
  title?: string,
): Promise<CopilotThread> {
  return copilotRequest<CopilotThread>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agent/threads`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(title ? { title } : {}),
    },
  );
}

export async function fetchAgentThread(
  projectId: string,
  threadId: string,
): Promise<CopilotThreadDetail> {
  return copilotRequest<CopilotThreadDetail>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agent/threads/${encodeURIComponent(threadId)}`,
  );
}

export async function sendAgentMessage(
  projectId: string,
  threadId: string,
  content: string,
): Promise<CopilotTurn> {
  return copilotRequest<CopilotTurn>(
    `/api/v1/projects/${encodeURIComponent(projectId)}/agent/threads/${encodeURIComponent(
      threadId,
    )}/messages`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
      // A turn runs up to maxSteps model calls; allow a full turn to finish.
      signal: AbortSignal.timeout(120_000),
    },
  );
}

async function copilotRequest<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, {
      cache: "no-store",
      ...init,
      signal: init?.signal ?? AbortSignal.timeout(10_000),
    });
  } catch (error) {
    if (error instanceof Error && error.name === "TimeoutError") {
      throw new ApiRequestError("Copilot request timed out", {
        status: 0,
        code: "API_TIMEOUT",
      });
    }
    throw new ApiRequestError("Copilot request failed", {
      status: 0,
      code: "API_UNREACHABLE",
    });
  }

  if (!response.ok) {
    let payload: {
      code?: string;
      message?: string;
      requestId?: string;
      details?: unknown[];
    } | null = null;
    try {
      payload = (await response.json()) as {
        error?: { code?: string; message?: string; requestId?: string; details?: unknown[] };
      } & { code?: string; message?: string };
      const envelope = payload as never as {
        error?: { code?: string; message?: string; requestId?: string; details?: unknown[] };
      };
      if (envelope.error) {
        payload = envelope.error;
      }
    } catch {
      payload = null;
    }
    throw new ApiRequestError(
      payload?.message ?? `Copilot request returned HTTP ${response.status}`,
      {
        status: response.status,
        code: payload?.code ?? "HTTP_ERROR",
        requestId: payload?.requestId,
        details: payload?.details ?? [],
      },
    );
  }

  try {
    return (await response.json()) as T;
  } catch {
    throw new ApiRequestError("Copilot request returned invalid JSON", {
      status: response.status,
      code: "INVALID_API_RESPONSE",
    });
  }
}
