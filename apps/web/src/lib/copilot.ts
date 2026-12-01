import { apiBaseUrl, apiPublicBaseUrl, ApiRequestError } from "@/lib/api";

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

/**
 * Rebuild a finished turn's canonical response from persistence: the run read
 * (full tool traces, citations, proposals) plus thread messages for the user
 * and assistant records. Used after a streamed turn completes so the rendered
 * history is identical to the synchronous turn path.
 */
export async function fetchAgentTurn(
  projectId: string,
  threadId: string,
  runId: string,
): Promise<CopilotTurn> {
  const [detail, run] = await Promise.all([
    fetchAgentThread(projectId, threadId),
    copilotRequest<CopilotRun>(
      `/api/v1/projects/${encodeURIComponent(projectId)}/agent/runs/${encodeURIComponent(runId)}`,
    ),
  ]);
  const userMessages = detail.messages.filter((message) => message.role === "user");
  const assistantMessages = detail.messages.filter((message) => message.role === "assistant");
  const userMessage = userMessages[userMessages.length - 1];
  const assistantMessage = assistantMessages[assistantMessages.length - 1];
  if (!userMessage || !assistantMessage) {
    throw new ApiRequestError("Turn messages are not persisted yet", {
      status: 0,
      code: "INVALID_API_RESPONSE",
    });
  }
  return {
    thread: detail.thread,
    run,
    userMessage,
    assistantMessage,
    citations: run.citations,
    proposals: run.proposals,
  };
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

/**
 * Progressive events from the SSE turn endpoint. Shapes mirror the payloads
 * emitted by `odp_db.agent_service.send_message`; `error` is the terminal
 * frame the API route emits when the turn thread itself crashes.
 */
export type CopilotStreamEvent =
  | {
      type: "run_started";
      runId: string;
      threadId: string;
      provider: string;
      model: string;
      userMessageId: string;
    }
  | { type: "step_started"; step: number }
  | {
      type: "tool_result";
      step: number;
      tool: string;
      status: string;
      latencyMs: number;
      proposal: boolean;
      executionId: string | null;
      error: { code?: string; message?: string } | null;
    }
  | { type: "citations"; items: CopilotCitation[] }
  | { type: "token"; delta: string }
  | { type: "assistant_message"; messageId: string; content: string }
  | {
      type: "run_completed";
      runId: string;
      threadId: string;
      status: string;
      steps: number;
      usage: Record<string, unknown>;
      citations: CopilotCitation[];
      proposals: CopilotProposal[];
    }
  | { type: "run_failed"; runId?: string; threadId?: string; errorCode: string; message: string }
  | { type: "error"; errorCode: string; message: string };

/**
 * POST one agent turn and stream back progressive SSE events.
 *
 * Auth/thread/model/guardrail problems arrive as structured JSON before the
 * stream opens and are re-thrown as `ApiRequestError`. The caller decides how
 * to render frames; the run always finishes and persists server-side even if
 * the browser disconnects, so callers should reload the thread on errors.
 */
export async function streamAgentMessage(
  projectId: string,
  threadId: string,
  content: string,
  onEvent: (event: CopilotStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const path = `/api/v1/projects/${encodeURIComponent(projectId)}/agent/threads/${encodeURIComponent(
    threadId,
  )}/messages/stream`;
  let response: Response;
  try {
    response = await fetch(`${apiPublicBaseUrl()}${path}`, {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content }),
      signal: signal ?? AbortSignal.timeout(150_000),
    });
  } catch (error) {
    throw new ApiRequestError("Copilot 流式请求失败", {
      status: 0,
      code: error instanceof Error && error.name === "TimeoutError" ? "API_TIMEOUT" : "API_UNREACHABLE",
    });
  }

  if (!response.ok || !response.body) {
    // Validation failures arrive as a structured JSON error envelope.
    let code = "HTTP_ERROR";
    let message = `Copilot stream returned HTTP ${response.status}`;
    let requestId: string | undefined;
    let details: unknown[] = [];
    try {
      const payload = (await response.json()) as {
        error?: { code?: string; message?: string; requestId?: string; details?: unknown[] };
      };
      code = payload?.error?.code ?? "HTTP_ERROR";
      message = payload?.error?.message ?? message;
      requestId = payload?.error?.requestId;
      details = payload?.error?.details ?? [];
    } catch {
      // Non-JSON body; keep the generic message.
    }
    throw new ApiRequestError(message, { status: response.status, code, requestId, details });
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    let read: ReadableStreamReadResult<Uint8Array>;
    try {
      read = await reader.read();
    } catch (error) {
      if (error instanceof Error && error.name === "TimeoutError") {
        throw new ApiRequestError("Copilot 流式请求超时", { status: 0, code: "API_TIMEOUT" });
      }
      throw new ApiRequestError("Copilot 流式请求失败", { status: 0, code: "API_UNREACHABLE" });
    }
    if (read.done) {
      break;
    }
    buffer += decoder.decode(read.value, { stream: true });
    let boundary = buffer.indexOf("\n\n");
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = parseSseBlock(block);
      if (event) {
        onEvent(event);
      }
      boundary = buffer.indexOf("\n\n");
    }
  }
  const tail = parseSseBlock(buffer);
  if (tail) {
    onEvent(tail);
  }
}

function parseSseBlock(block: string): CopilotStreamEvent | null {
  const normalized = block.replace(/\r/g, "");
  if (!normalized.trim()) {
    return null;
  }
  let name = "message";
  let data = "";
  for (const line of normalized.split("\n")) {
    if (line.startsWith("event:")) {
      name = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data += line.slice("data:".length).trimStart();
    }
  }
  if (!data) {
    return null;
  }
  let payload: unknown;
  try {
    payload = JSON.parse(data);
  } catch {
    throw new ApiRequestError("Copilot 流式帧不是合法 JSON", {
      status: 0,
      code: "INVALID_API_RESPONSE",
    });
  }
  if (typeof payload === "object" && payload !== null && "type" in payload) {
    return payload as CopilotStreamEvent;
  }
  if (typeof payload === "object" && payload !== null) {
    return { type: name, ...payload } as CopilotStreamEvent;
  }
  return null;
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
