"use client";

import { useCallback, useEffect, useState } from "react";

import { apiPut } from "@/components/settings/settings-client";
import type { ModelUsage, ProjectModelConfig } from "@/lib/api";

/** Project model configuration and token/cost usage (P1-6a). */
export function ModelOperationsPanel({
  projectId,
  projectSlug,
}: {
  projectId: string;
  projectSlug: string;
}) {
  const [config, setConfig] = useState<ProjectModelConfig | null>(null);
  const [usage, setUsage] = useState<ModelUsage | null>(null);
  const [form, setForm] = useState<Partial<ProjectModelConfig>>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    const [configResponse, usageResponse] = await Promise.all([
      fetch(`/api/backend/v1/projects/${projectId}/model-config`, { cache: "no-store" }),
      fetch(`/api/backend/v1/projects/${projectId}/model-usage?days=30`, { cache: "no-store" }),
    ]);
    if (!configResponse.ok || !usageResponse.ok) {
      setError("加载模型配置或用量失败");
      return;
    }
    const nextConfig = (await configResponse.json()) as ProjectModelConfig;
    setConfig(nextConfig);
    setForm({
      provider: nextConfig.provider,
      model: nextConfig.model,
      baseUrl: nextConfig.baseUrl ?? "",
      secretRef: nextConfig.secretRef ?? "",
      timeoutSeconds: nextConfig.timeoutSeconds,
      maxSteps: nextConfig.maxSteps,
      maxOutputTokens: nextConfig.maxOutputTokens,
      temperature: nextConfig.temperature,
      inputCostPerMillion: nextConfig.inputCostPerMillion,
      outputCostPerMillion: nextConfig.outputCostPerMillion,
      budgetUsd: nextConfig.budgetUsd,
      budgetWindowDays: nextConfig.budgetWindowDays,
      degradeModel: nextConfig.degradeModel ?? "",
      enabled: nextConfig.enabled,
    });
    setUsage((await usageResponse.json()) as ModelUsage);
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    if (!config) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPut(
      `v1/projects/${projectId}/model-config`,
      {
        provider: form.provider,
        model: form.model,
        baseUrl: form.baseUrl || null,
        secretRef: form.secretRef || null,
        timeoutSeconds: Number(form.timeoutSeconds),
        maxSteps: Number(form.maxSteps),
        maxOutputTokens: Number(form.maxOutputTokens),
        temperature: Number(form.temperature),
        inputCostPerMillion: Number(form.inputCostPerMillion),
        outputCostPerMillion: Number(form.outputCostPerMillion),
        budgetUsd: form.budgetUsd === null || form.budgetUsd === undefined ? null : Number(form.budgetUsd),
        budgetWindowDays: Number(form.budgetWindowDays),
        degradeModel: form.degradeModel?.trim() || null,
        enabled: Boolean(form.enabled),
      },
      `"${config.revision}"`,
    );
    setBusy(false);
    if (!result.ok) {
      setError(`保存失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice("模型配置已保存。");
    await load();
  }

  function setField<K extends keyof ProjectModelConfig>(key: K, value: ProjectModelConfig[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">模型配置</h2>
            <p className="mt-1 text-xs leading-5 text-ink/50">
              当前项目 {projectSlug} 的 Copilot / Agent 模型；密钥只保存引用名，不在页面显示明文。保存使用 If-Match revision。
            </p>
          </div>
          {config ? (
            <span className="rounded-full bg-ink/5 px-3 py-1 text-xs text-ink/60">
              r{config.revision} · {config.configured ? "已配置" : "默认/mock"}
            </span>
          ) : null}
        </div>
        {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}
        {notice ? <p className="mt-3 text-xs text-emerald-700">{notice}</p> : null}
        {config ? (
          <form onSubmit={save} className="mt-4 grid gap-4 md:grid-cols-2">
            <label className="text-xs text-ink/60">
              提供方
              <select
                value={form.provider ?? "mock"}
                onChange={(event) => setField("provider", event.target.value as ProjectModelConfig["provider"])}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              >
                <option value="mock">Mock（本地演示）</option>
                <option value="openai">OpenAI 兼容</option>
              </select>
            </label>
            <label className="text-xs text-ink/60">
              模型
              <input
                value={form.model ?? ""}
                onChange={(event) => setField("model", event.target.value)}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              Base URL
              <input
                value={form.baseUrl ?? ""}
                onChange={(event) => setField("baseUrl", event.target.value)}
                placeholder="https://api.example.com/v1"
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              密钥引用（环境变量名）
              <input
                value={form.secretRef ?? ""}
                onChange={(event) => setField("secretRef", event.target.value)}
                placeholder="ODP_MODEL_API_KEY"
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              最大步骤
              <input
                type="number"
                min={1}
                max={12}
                value={form.maxSteps ?? 1}
                onChange={(event) => setField("maxSteps", Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              最大输出 token
              <input
                type="number"
                min={1}
                max={8192}
                value={form.maxOutputTokens ?? 1}
                onChange={(event) => setField("maxOutputTokens", Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              输入成本（USD / 百万 token）
              <input
                type="number"
                step="0.01"
                min={0}
                value={form.inputCostPerMillion ?? 0}
                onChange={(event) => setField("inputCostPerMillion", Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              输出成本（USD / 百万 token）
              <input
                type="number"
                step="0.01"
                min={0}
                value={form.outputCostPerMillion ?? 0}
                onChange={(event) => setField("outputCostPerMillion", Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              预算上限（USD，留空不限制）
              <input
                type="number"
                step="0.01"
                min={0}
                value={form.budgetUsd ?? ""}
                onChange={(event) => setField("budgetUsd", event.target.value === "" ? null : Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60">
              预算窗口（天）
              <input
                type="number"
                min={1}
                max={365}
                value={form.budgetWindowDays ?? 30}
                onChange={(event) => setField("budgetWindowDays", Number(event.target.value))}
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="text-xs text-ink/60 md:col-span-2">
              超限降级模型（留空则拒绝调用）
              <input
                value={form.degradeModel ?? ""}
                onChange={(event) => setField("degradeModel", event.target.value)}
                placeholder="mock-lite"
                className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
              />
            </label>
            <label className="flex items-center gap-2 text-xs text-ink/60 md:col-span-2">
              <input
                type="checkbox"
                checked={Boolean(form.enabled)}
                onChange={(event) => setField("enabled", event.target.checked)}
              />
              启用 Copilot / Agent
            </label>
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40 md:col-span-2"
            >
              {busy ? "保存中…" : "保存配置"}
            </button>
          </form>
        ) : null}
      </section>

      <section className="rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold">Token 与成本用量（近 30 天）</h2>
        {usage ? (
          <>
            <div className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {[
                ["调用次数", usage.totals.calls],
                ["成功 / 失败", `${usage.totals.succeeded} / ${usage.totals.failed}`],
                ["总 token", usage.totals.totalTokens],
                ["成本 USD", usage.totals.costUsd],
              ].map(([label, value]) => (
                <div key={String(label)} className="rounded-xl border border-ink/10 px-4 py-3">
                  <p className="text-xs text-ink/45">{label}</p>
                  <p className="mt-1 text-lg font-semibold">{String(value)}</p>
                </div>
              ))}
            </div>
            {usage.models.length === 0 ? (
              <p className="mt-4 text-sm text-ink/50">近 30 天没有模型调用记录。</p>
            ) : (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full min-w-[720px] text-left text-xs">
                  <thead className="border-b border-ink/10 text-ink/45">
                    <tr>
                      <th className="py-2 pr-3">模型</th>
                      <th className="py-2 pr-3">调用</th>
                      <th className="py-2 pr-3">成功/失败</th>
                      <th className="py-2 pr-3">输入 token</th>
                      <th className="py-2 pr-3">输出 token</th>
                      <th className="py-2 pr-3">成本 USD</th>
                      <th className="py-2">平均延迟</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-ink/5">
                    {usage.models.map((item) => (
                      <tr key={`${item.provider}-${item.model}`} className="py-2">
                        <td className="py-2 pr-3 font-mono">
                          {item.provider}/{item.model}
                        </td>
                        <td className="py-2 pr-3">{item.calls}</td>
                        <td className="py-2 pr-3">
                          {item.succeeded}/{item.failed}
                        </td>
                        <td className="py-2 pr-3">{item.promptTokens}</td>
                        <td className="py-2 pr-3">{item.completionTokens}</td>
                        <td className="py-2 pr-3">{item.costUsd}</td>
                        <td className="py-2">{item.avgLatencyMs} ms</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        ) : null}
      </section>
    </div>
  );
}
