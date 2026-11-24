"use client";

import { useState } from "react";

import type { AgentEvalReport } from "@/lib/api";

/** Run and display the deterministic golden agent evaluation suite. */
export function AgentEvalPanel({ projectId }: { projectId: string }) {
  const [report, setReport] = useState<AgentEvalReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const response = await fetch(
        `/api/backend/v1/projects/${projectId}/agent/eval/run`,
        { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
      );
      if (!response.ok) {
        const payload = (await response.json().catch(() => ({}))) as {
          error?: { code?: string; message?: string };
        };
        throw new Error(
          `${payload.error?.message ?? "HTTP " + response.status}${payload.error?.code ? ` (${payload.error.code})` : ""}`,
        );
      }
      setReport((await response.json()) as AgentEvalReport);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "评测失败");
      setReport(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">Golden 评测套件</h2>
            <p className="mt-1 text-xs leading-5 text-ink/50">
              用确定性 mock 模型跑一遍内置用例，检查工具选择、对象引用、护栏拦截与动作提案；运行产生的会话会在返回前清理。
            </p>
          </div>
          <button
            type="button"
            onClick={() => void run()}
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            {busy ? "运行中…" : "运行评测"}
          </button>
        </div>
        {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}
      </section>

      {report ? (
        <>
          <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {[
              ["套件", report.suite],
              ["通过", `${report.passed}/${report.total}`],
              ["失败", report.failed],
              ["结果", report.ok ? "全部通过" : "存在失败"],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-2xl border border-ink/10 bg-white p-4">
                <p className="text-xs text-ink/45">{label}</p>
                <p className="mt-1 text-lg font-semibold">{String(value)}</p>
              </div>
            ))}
          </section>
          <section className="overflow-x-auto rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
            <table className="w-full min-w-[900px] text-left text-xs">
              <thead className="border-b border-ink/10 text-ink/45">
                <tr>
                  <th className="py-2 pr-3">用例</th>
                  <th className="py-2 pr-3">结果</th>
                  <th className="py-2 pr-3">工具 / 引用</th>
                  <th className="py-2 pr-3">状态 / 错误</th>
                  <th className="py-2">耗时</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {report.results.map((item) => (
                  <tr key={item.id} className="align-top">
                    <td className="py-2 pr-3">
                      <span className="font-mono">{item.id}</span>
                      <span className="mt-1 block text-ink/50">{item.content.slice(0, 120)}</span>
                    </td>
                    <td className="py-2 pr-3">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] ${
                          item.passed
                            ? "bg-emerald-100 text-emerald-700"
                            : "bg-rose-100 text-rose-700"
                        }`}
                      >
                        {item.passed ? "通过" : "失败"}
                      </span>
                      {item.failures.length > 0 ? (
                        <span className="mt-1 block text-rose-700">{item.failures.join("；")}</span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3 text-ink/55">
                      {item.toolNames.join("、") || "—"}
                      {item.citationKeys.length > 0 ? (
                        <span className="mt-1 block font-mono text-[10px] text-ink/40">
                          {item.citationKeys.slice(0, 3).join("、")}
                        </span>
                      ) : null}
                    </td>
                    <td className="py-2 pr-3 text-ink/55">
                      {item.status ?? "—"}
                      {item.errorCode ? <span className="ml-1 font-mono">{item.errorCode}</span> : null}
                    </td>
                    <td className="py-2">{item.durationMs} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      ) : null}
    </div>
  );
}
