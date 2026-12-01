"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  copilotBootstrapAction,
  copilotLoadThreadAction,
  copilotLoadTurnAction,
  copilotNewThreadAction,
  copilotSendMessageAction,
} from "@/components/copilot/actions";
import {
  streamAgentMessage,
} from "@/lib/copilot";
import type {
  CopilotCitation,
  CopilotModelConfig,
  CopilotProposal,
  CopilotStreamEvent,
  CopilotThread,
  CopilotThreadDetail,
  CopilotToolTrace,
  CopilotTurn,
} from "@/lib/copilot";
import { ApiRequestError } from "@/lib/api";
import type { ActionRequestResult } from "@/lib/action-data";

type ChatRecord =
  | { kind: "user"; id: string; content: string }
  | { kind: "tool"; id: string; trace: CopilotToolTrace }
  | {
      kind: "assistant";
      id: string;
      content: string;
      citations: CopilotCitation[];
      proposals: CopilotProposal[];
    };

/** Progressive activity of the turn currently streaming in. */
type LiveTurn = {
  step: number;
  tools: Array<{ key: string; tool: string; status: string }>;
  citations: number;
  assistant: string | null;
};

type CopilotDockProps = {
  tenant: string;
  project: string;
  ontologyBase: string;
  actionsBase: string;
  /** Page-contextual suggestion prompts shown above the input. */
  suggestions?: string[];
  title?: string;
};

type CopilotFailure = Extract<ActionRequestResult<unknown>, { ok: false }>;

export function CopilotDock({
  tenant,
  project,
  ontologyBase,
  actionsBase,
  suggestions = [],
  title = "Copilot",
}: CopilotDockProps) {
  const [open, setOpen] = useState(false);
  const [booted, setBooted] = useState(false);
  const [modelConfig, setModelConfig] = useState<CopilotModelConfig | null>(null);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [threads, setThreads] = useState<CopilotThread[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [history, setHistory] = useState<ChatRecord[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [live, setLive] = useState<LiveTurn | null>(null);
  const [failure, setFailure] = useState<CopilotFailure | null>(null);
  const [bootFailure, setBootFailure] = useState<CopilotFailure | null>(null);
  const [expandedTrace, setExpandedTrace] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const selectThread = useCallback(
    async (threadId: string) => {
      setActiveThreadId(threadId);
      const result = await copilotLoadThreadAction({ tenant, project, threadId });
      if (!result.ok) {
        setFailure(result);
        return;
      }
      setFailure(null);
      const detail = result.data as CopilotThreadDetail;
      setHistory(chatHistoryFromMessages(detail));
    },
    [tenant, project],
  );

  useEffect(() => {
    if (!open || booted) {
      return;
    }
    let cancelled = false;
    void (async () => {
      const result = await copilotBootstrapAction({ tenant, project });
      if (cancelled) {
        return;
      }
      setBooted(true);
      if (!result.ok) {
        setBootFailure(result);
        return;
      }
      setModelConfig(result.data.modelConfig);
      setThreads(result.data.threads);
      setProjectId(result.data.projectId);
      const [latest] = result.data.threads;
      if (latest) {
        void selectThread(latest.id);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [open, booted, tenant, project, selectThread]);

  useEffect(() => {
    const node = scrollRef.current;
    if (node) {
      node.scrollTop = node.scrollHeight;
    }
  }, [history, open, sending]);

  async function newThread() {
    setFailure(null);
    setExpandedTrace(null);
    const result = await copilotNewThreadAction({ tenant, project });
    if (!result.ok) {
      setFailure(result);
      return;
    }
    const thread = result.data as CopilotThread;
    setThreads((current) => [thread, ...current.filter((item) => item.id !== thread.id)]);
    setActiveThreadId(thread.id);
    setHistory([]);
  }

  async function send(content: string) {
    const message = content.trim();
    if (!message || sending) {
      return;
    }
    setFailure(null);

    let threadId = activeThreadId;
    if (!threadId) {
      const result = await copilotNewThreadAction({ tenant, project });
      if (!result.ok) {
        setFailure(result);
        return;
      }
      const thread = result.data as CopilotThread;
      threadId = thread.id;
      setThreads((current) => [thread, ...current.filter((item) => item.id !== thread.id)]);
      setActiveThreadId(thread.id);
      setHistory([]);
    }

    const optimisticId = `pending-${Date.now()}`;
    setHistory((current) => [
      ...current,
      { kind: "user", id: optimisticId, content: message },
    ]);
    setDraft("");
    setSending(true);
    setExpandedTrace(null);
    setLive({ step: 0, tools: [], citations: 0, assistant: null });
    const turnRef: { runId: string | null } = { runId: null };

    try {
      if (projectId) {
        const streamFailure = await runStreamTurn(
          projectId,
          threadId,
          message,
          turnRef,
        );
        if (streamFailure) {
          setFailure(streamFailure);
        }
        await refreshTurnFromPersistence(threadId, turnRef.runId, optimisticId);
      } else {
        const result = await copilotSendMessageAction({
          tenant,
          project,
          threadId,
          content: message,
        });
        if (!result.ok) {
          setFailure(result);
          return;
        }
        appendTurnRecords(result.data as CopilotTurn, optimisticId);
      }
    } catch (error) {
      setFailure(failureFromError(error));
      // The run always finishes server-side; show whatever persisted.
      await refreshTurnFromPersistence(threadId, turnRef.runId, optimisticId);
    } finally {
      setLive(null);
      setSending(false);
    }
  }

  /**
   * Stream one turn via the API's SSE endpoint, feeding progressive state into
   * `live`. Returns a failure built from `run_failed`/`error` frames if the
   * turn itself failed server-side.
   */
  async function runStreamTurn(
    streamProjectId: string,
    threadId: string,
    content: string,
    turnRef: { runId: string | null },
  ): Promise<CopilotFailure | null> {
    let turnFailure: CopilotFailure | null = null;
    await streamAgentMessage(
      streamProjectId,
      threadId,
      content,
      (event: CopilotStreamEvent) => {
        switch (event.type) {
          case "run_started":
            turnRef.runId = event.runId;
            break;
          case "step_started":
            setLive((current) => (current ? { ...current, step: event.step } : current));
            break;
          case "tool_result":
            setLive((current) =>
              current
                ? {
                    ...current,
                    tools: [
                      ...current.tools,
                      {
                        key: `${event.step}-${current.tools.length}`,
                        tool: event.tool,
                        status: event.status,
                      },
                    ],
                  }
                : current,
            );
            break;
          case "citations":
            setLive((current) => (current ? { ...current, citations: event.items.length } : current));
            break;
          case "token":
            setLive((current) =>
              current
                ? { ...current, assistant: `${current.assistant ?? ""}${event.delta}` }
                : current,
            );
            break;
          case "assistant_message":
            // The final frame is canonical; replace any streamed deltas.
            setLive((current) => (current ? { ...current, assistant: event.content } : current));
            break;
          case "run_completed":
            turnRef.runId = turnRef.runId ?? event.runId;
            break;
          case "run_failed":
          case "error":
            turnFailure = {
              ok: false,
              code: event.errorCode,
              message: event.message,
              details: [],
            } as CopilotFailure;
            break;
        }
      },
      AbortSignal.timeout(150_000),
    );
    return turnFailure;
  }

  /**
   * Replace optimistic history with the persisted canonical records after a
   * streamed (or failed-stream) turn. The optimistic bubble is always dropped
   * in favour of whatever the server persisted.
   */
  async function refreshTurnFromPersistence(
    threadId: string,
    runId: string | null,
    optimisticId: string,
  ): Promise<void> {
    if (runId) {
      const turnResult = await copilotLoadTurnAction({ tenant, project, threadId, runId });
      if (turnResult.ok) {
        appendTurnRecords(turnResult.data as CopilotTurn, optimisticId);
        return;
      }
    }
    const detail = await copilotLoadThreadAction({ tenant, project, threadId });
    if (detail.ok) {
      setHistory((current) => [
        ...current.filter((item) => item.id !== optimisticId),
        ...chatHistoryFromMessages(detail.data as CopilotThreadDetail),
      ]);
    }
  }

  function appendTurnRecords(turn: CopilotTurn, optimisticId: string): void {
    setHistory((current) => [
      ...current.filter((item) => item.id !== optimisticId),
      ...chatRecordsFromTurn(turn),
    ]);
  }

  const modelDisabled = modelConfig !== null && !modelConfig.enabled;
  const inputDisabled = sending || modelDisabled;

  return (
    <>
      {!open ? (
        <button
          type="button"
          aria-label="打开 Copilot 对话"
          onClick={() => setOpen(true)}
          className="fixed bottom-6 right-6 z-40 flex h-14 w-14 items-center justify-center rounded-full bg-ink text-lg font-bold text-white shadow-lg transition hover:bg-accent"
        >
          ✦
        </button>
      ) : null}

      {open ? (
        <aside
          aria-label={title}
          className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[460px] flex-col border-l border-ink/10 bg-paper shadow-2xl"
        >
          <header className="space-y-2.5 border-b border-ink/10 bg-white px-4 py-3">
            <div className="flex items-center gap-2">
              <p className="text-sm font-bold text-ink">{title}</p>
              <ModelBadge config={modelConfig} />
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="关闭 Copilot 对话"
                className="ml-auto rounded-lg border border-ink/10 px-2.5 py-1 text-xs text-ink/60 hover:bg-ink/5"
              >
                关闭
              </button>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={activeThreadId ?? ""}
                onChange={(event) => {
                  const next = event.target.value;
                  setFailure(null);
                  setExpandedTrace(null);
                  if (next) {
                    void selectThread(next);
                  } else {
                    setActiveThreadId(null);
                    setHistory([]);
                  }
                }}
                className="min-w-0 flex-1 truncate rounded-lg border border-ink/10 bg-paper px-2 py-1.5 text-xs text-ink/80"
              >
                <option value="">新对话（未创建）</option>
                {threads.map((thread) => (
                  <option key={thread.id} value={thread.id}>
                    {thread.title}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void newThread()}
                className="shrink-0 rounded-lg border border-ink/10 px-2.5 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5"
              >
                新建
              </button>
            </div>
          </header>

          <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
            {modelDisabled ? (
              <p className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800">
                项目模型未启用，管理员可在设计器的模型配置中开启后再使用 Copilot。
              </p>
            ) : null}

            {bootFailure ? (
              <FailureNotice failure={bootFailure} onDismiss={() => setBootFailure(null)} />
            ) : null}

            {history.length === 0 && !sending ? (
              <EmptyWelcome
                suggestions={modelDisabled ? [] : suggestions}
                onPick={(suggestion) => void send(suggestion)}
              />
            ) : null}

            {history.map((record) =>
              record.kind === "user" ? (
                <UserBubble key={record.id} content={record.content} />
              ) : record.kind === "tool" ? (
                <TraceNode
                  key={record.id}
                  trace={record.trace}
                  open={expandedTrace === record.id}
                  onToggle={() =>
                    setExpandedTrace((current) => (current === record.id ? null : record.id))
                  }
                />
              ) : (
                <AssistantRecord
                  key={record.id}
                  record={record}
                  ontologyBase={ontologyBase}
                  actionsBase={actionsBase}
                />
              ),
            )}

            {sending && live ? (
              <div className="space-y-2">
                {live.tools.map((toolEntry) => (
                  <div
                    key={toolEntry.key}
                    className="inline-flex items-center gap-2 rounded-xl border border-ink/10 bg-white px-3 py-1.5 text-xs text-ink/55"
                  >
                    <span className="font-mono font-semibold">{toolEntry.tool}</span>
                    <span
                      className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
                        toolEntry.status === "failed"
                          ? "bg-rose-50 text-rose-600"
                          : toolEntry.status === "proposal"
                            ? "bg-amber-50 text-amber-700"
                            : "bg-ink/5 text-ink/60"
                      }`}
                    >
                      {traceStatusLabel(toolEntry.status)}
                    </span>
                    {toolEntry.status === "proposal" ? <span className="text-amber-700">待审批 →</span> : null}
                  </div>
                ))}
                {live.assistant !== null ? (
                  <div className="max-w-[92%] whitespace-pre-wrap rounded-2xl rounded-bl-sm border border-ink/10 bg-white px-3.5 py-2.5 text-sm leading-6 text-ink/85">
                    {live.assistant}
                  </div>
                ) : null}
                <p className="px-1 text-xs text-ink/40">
                  {live.assistant !== null
                    ? "收尾中（记录落库）…"
                    : live.step > 0
                      ? `执行中（step ${live.step}/${modelConfig?.maxSteps ?? 6}，受治理工具调用）${live.citations > 0 ? ` · 已引用 ${live.citations} 个对象` : ""}…`
                      : "正在启动运行…"}
                </p>
              </div>
            ) : null}

            {failure ? (
              <FailureNotice failure={failure} onDismiss={() => setFailure(null)} />
            ) : null}
          </div>

          <footer className="space-y-2 border-t border-ink/10 bg-white px-4 py-3">
            {suggestions.length > 0 && history.length > 0 ? (
              <div className="flex gap-1.5 overflow-x-auto pb-0.5">
                {suggestions.slice(0, 3).map((suggestion) => (
                  <button
                    key={suggestion}
                    type="button"
                    disabled={inputDisabled}
                    onClick={() => void send(suggestion)}
                    className="shrink-0 rounded-full border border-ink/10 px-2.5 py-1 text-[11px] text-ink/60 hover:border-accent/40 hover:text-ink disabled:opacity-40"
                  >
                    {suggestion.length > 22 ? `${suggestion.slice(0, 22)}…` : suggestion}
                  </button>
                ))}
              </div>
            ) : null}
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void send(draft);
              }}
              className="flex items-end gap-2"
            >
              <textarea
                value={draft}
                rows={2}
                disabled={inputDisabled}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void send(draft);
                  }
                }}
                placeholder={
                  modelDisabled ? "项目模型未启用" : "询问本体数据，或输入 call <tool> <json> 脚本化驱动"
                }
                className="max-h-40 min-w-0 flex-1 resize-none rounded-xl border border-ink/10 bg-paper px-3 py-2 text-sm outline-none focus:border-accent/40 disabled:opacity-60"
              />
              <button
                type="submit"
                disabled={inputDisabled || !draft.trim()}
                className="shrink-0 rounded-xl bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-40"
              >
                {sending ? "执行中…" : "发送"}
              </button>
            </form>
            <p className="text-[10.5px] leading-4 text-ink/35">
              数据读取与动作执行都走注册的 MCP 工具；需人工审批的高风险动作只会生成审批提案，Agent 无法自我审批。
            </p>
          </footer>
        </aside>
      ) : null}
    </>
  );
}

function EmptyWelcome({
  suggestions,
  onPick,
}: {
  suggestions: string[];
  onPick: (suggestion: string) => void;
}) {
  return (
    <div className="rounded-xl border border-ink/10 bg-white px-3 py-4 text-xs leading-5 text-ink/55">
      <p className="font-semibold text-ink/70">受治理的项目 Copilot</p>
      <p className="mt-1">通过 MCP 工具查询本体数据；高风险动作只生成审批提案，由人工审批后执行。</p>
      {suggestions.length > 0 ? (
        <div className="mt-3 space-y-1.5">
          <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/35">
            试一试
          </p>
          <ul className="space-y-1.5">
            {suggestions.map((suggestion) => (
              <li key={suggestion}>
                <button
                  type="button"
                  onClick={() => onPick(suggestion)}
                  className="w-full rounded-lg border border-ink/10 bg-paper px-2.5 py-2 text-left text-[11.5px] leading-5 text-ink/70 hover:border-accent/40 hover:text-ink"
                >
                  {suggestion}
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

function ModelBadge({ config }: { config: CopilotModelConfig | null }) {
  if (!config) {
    return (
      <span className="rounded-full border border-ink/10 bg-ink/5 px-2 py-0.5 text-[10.5px] text-ink/45">
        配置加载失败
      </span>
    );
  }
  if (!config.enabled) {
    return (
      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10.5px] text-amber-700">
        未启用
      </span>
    );
  }
  return (
    <span className="rounded-full border border-accent/20 bg-accent/10 px-2 py-0.5 font-mono text-[10.5px] text-accent">
      {config.provider} · {config.model}
    </span>
  );
}

function UserBubble({ content }: { content: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-ink px-3.5 py-2.5 text-sm leading-6 text-white">
        {content}
      </p>
    </div>
  );
}

function AssistantRecord({
  record,
  ontologyBase,
  actionsBase,
}: {
  record: Extract<ChatRecord, { kind: "assistant" }>;
  ontologyBase: string;
  actionsBase: string;
}) {
  return (
    <div className="space-y-2">
      <div className="max-w-[92%] rounded-2xl rounded-bl-sm border border-ink/10 bg-white px-3.5 py-2.5 text-sm leading-6 text-ink/85">
        {record.content ? (
          <p className="whitespace-pre-wrap">{record.content}</p>
        ) : (
          <p className="text-ink/45">（无文本回复）</p>
        )}
      </div>
      {record.proposals.length > 0 ? (
        <ProposalList proposals={record.proposals} actionsBase={actionsBase} />
      ) : null}
      {record.citations.length > 0 ? (
        <CitationChips citations={record.citations} ontologyBase={ontologyBase} />
      ) : null}
    </div>
  );
}

function ProposalList({
  proposals,
  actionsBase,
}: {
  proposals: CopilotProposal[];
  actionsBase: string;
}) {
  return (
    <div className="ml-1 space-y-2">
      {proposals.map((proposal) => (
        <div
          key={proposal.executionId}
          className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full border border-amber-300 bg-white px-1.5 py-0.5 text-[10.5px] font-semibold">
              审批提案
            </span>
            <span className="font-mono text-[11px]">{proposal.actionType}</span>
            <span className="text-[10.5px] opacity-75">step {proposal.step}</span>
          </div>
          <p className="mt-1">
            动作已提交为执行 <span className="font-mono">{proposal.executionId}</span>，状态{" "}
            {proposal.status}；需人工审批后写回，Agent 不会自行批准。
          </p>
          <Link
            href={`${actionsBase}/actions/executions/${encodeURIComponent(proposal.executionId)}`}
            className="mt-1 inline-block font-semibold text-accent hover:underline"
          >
            查看执行与审批 →
          </Link>
        </div>
      ))}
    </div>
  );
}

function CitationChips({
  citations,
  ontologyBase,
}: {
  citations: CopilotCitation[];
  ontologyBase: string;
}) {
  const shown = citations.slice(0, 8);
  return (
    <div className="flex flex-wrap gap-1.5 pl-1">
      {shown.map((citation, index) => (
        <Link
          key={`${citation.objectType}-${citation.primaryKey}-${index}`}
          href={`${ontologyBase}/data/${encodeURIComponent(citation.objectType)}/${encodeURIComponent(citation.primaryKey)}`}
          className="rounded-full border border-ink/10 bg-white px-2 py-0.5 text-[11px] text-ink/60 transition hover:border-accent/40 hover:text-accent"
        >
          {citationTitleLabel(citation)}
        </Link>
      ))}
      <span className="px-1 py-0.5 text-[11px] text-ink/35">引用 {citations.length} 个对象</span>
    </div>
  );
}

function citationTitleLabel(citation: CopilotCitation): string {
  const title = typeof citation.title === "string" && citation.title ? citation.title : null;
  return title ?? `${citation.objectType} · ${citation.primaryKey}`;
}

function traceStatusLabel(status: string): string {
  switch (status) {
    case "failed":
      return "失败";
    case "proposal":
      return "提案";
    default:
      return "成功";
  }
}

/**
 * Live-run traces carry status, arguments, latency and errors from the turn
 * response. Historical tool messages only carry the tool name and result, so
 * they render as a minimal trace node.
 */
function TraceNode({
  trace,
  open,
  onToggle,
}: {
  trace: CopilotToolTrace;
  open: boolean;
  onToggle: () => void;
}) {
  const failed = trace.status === "failed";
  const proposal = trace.status === "proposal" || trace.proposal;
  const tone = failed
    ? "border-rose-200 bg-rose-50 text-rose-700"
    : proposal
      ? "border-amber-200 bg-amber-50 text-amber-700"
      : "border-ink/10 bg-white text-ink/55";
  const statusLabel = failed ? "失败" : proposal ? "提案" : "成功";
  return (
    <div className={`text-xs ${tone} rounded-xl border px-3 py-2`}>
      <button type="button" onClick={onToggle} className="flex w-full items-center gap-2 text-left">
        <span className={`font-mono font-semibold ${failed ? "" : "text-ink/80"}`}>{trace.tool}</span>
        <span className="rounded-full bg-white/70 px-1.5 py-0.5 text-[10px] font-medium">{statusLabel}</span>
        {trace.latencyMs > 0 ? (
          <span className="ml-auto font-mono text-[10px] opacity-60">{trace.latencyMs}ms</span>
        ) : null}
      </button>
      {open ? (
        <div className="mt-2 space-y-2 border-t border-ink/10 pt-2">
          {trace.step > 0 ? <p className="opacity-70">step {trace.step} · 受治理 MCP 工具调用</p> : null}
          {Object.keys(trace.arguments ?? {}).length > 0 ? (
            <pre className="max-h-32 overflow-auto rounded-lg bg-white/60 p-2 font-mono text-[10.5px] leading-4 opacity-80">
              {JSON.stringify(trace.arguments, null, 2)}
            </pre>
          ) : null}
          {trace.result ? (
            <pre className="max-h-40 overflow-auto rounded-lg bg-white/60 p-2 font-mono text-[10.5px] leading-4 opacity-80">
              {trace.result}
            </pre>
          ) : null}
          {trace.error ? (
            <p className="opacity-80">
              错误 {trace.error.code ?? "ERROR"}: {trace.error.message ?? ""}
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function FailureNotice({ failure, onDismiss }: { failure: CopilotFailure; onDismiss: () => void }) {
  return (
    <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs leading-5 text-rose-800">
      <div className="flex items-start gap-2">
        <span className="font-mono font-semibold">{failure.code}</span>
        <button
          type="button"
          onClick={onDismiss}
          className="ml-auto shrink-0 text-rose-600/60 hover:text-rose-800"
          aria-label="关闭错误提示"
        >
          ✕
        </button>
      </div>
      <p className="mt-0.5">{failure.message}</p>
      {failure.details.length > 0 ? (
        <ul className="mt-1 space-y-0.5 text-rose-700/80">
          {failure.details.slice(0, 5).map((issue, index) => (
            <li key={`${issue.code ?? issue.message ?? index}-${index}`}>
              {issue.path ? <span className="font-mono">{issue.path}</span> : null} {issue.message ?? ""}
            </li>
          ))}
        </ul>
      ) : null}
      {failure.requestId ? <p className="mt-1 text-rose-700/60">requestId {failure.requestId}</p> : null}
    </div>
  );
}

function chatHistoryFromMessages(detail: CopilotThreadDetail): ChatRecord[] {
  const records: ChatRecord[] = [];
  for (const message of detail.messages) {
    if (message.role === "user") {
      records.push({
        kind: "user",
        id: message.id,
        content: message.content ?? "",
      });
      continue;
    }
    if (message.role === "tool") {
      records.push({
        kind: "tool",
        id: message.id,
        trace: {
          step: 0,
          tool: message.toolCalls?.[0]?.name ?? "tool",
          arguments: {},
          actionType: null,
          status: "succeeded",
          proposal: false,
          executionId: null,
          error: null,
          latencyMs: 0,
          result: typeof message.content === "string" ? message.content : "",
        },
      });
      continue;
    }
    records.push({
      kind: "assistant",
      id: message.id,
      content: message.content ?? "",
      citations: message.citations ?? [],
      proposals: [],
    });
  }
  return records;
}

/**
 * Canonical records for one finished turn: live tool traces (facts include
 * arguments, latency, proposals) plus the assistant record carrying the turn
 * citations and approval proposals.
 */
function chatRecordsFromTurn(turn: CopilotTurn): ChatRecord[] {
  const records: ChatRecord[] = [];
  turn.run.toolCalls.forEach((trace, index) => {
    records.push({ kind: "tool", id: `trace-${trace.step}-${index}`, trace });
  });
  records.push({
    kind: "assistant",
    id: turn.assistantMessage.id,
    content: turn.assistantMessage.content ?? "",
    citations: turn.citations,
    proposals: turn.proposals,
  });
  return records;
}

/**
 * Client-side mirror of the server action `failure()` helper: converts a
 * thrown error (typically `ApiRequestError` from the SSE stream) into the
 * failure shape the FailureNotice component renders.
 */
function failureFromError(error: unknown): CopilotFailure {
  if (error instanceof ApiRequestError) {
    const details = error.details.slice(0, 8).map((detail) => {
      const record = typeof detail === "object" && detail !== null ? (detail as Record<string, unknown>) : {};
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
      details,
      requestId: error.requestId,
    } as CopilotFailure;
  }
  return {
    ok: false,
    code: "COPILOT_ERROR",
    message: error instanceof Error ? error.message : "Copilot request failed",
    details: [],
  } as CopilotFailure;
}
