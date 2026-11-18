"use client";

import { useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { SettingsProject, WebhookSubscription } from "@/lib/settings";

const TOPIC_OPTIONS = [
  { value: "action.*", label: "动作执行", hint: "action.executed 等" },
  { value: "object.created", label: "对象创建", hint: "新建对象实例" },
  { value: "object.*", label: "对象全部事件", hint: "创建/更新/归档" },
  { value: "import.completed", label: "导入完成", hint: "CSV 导入任务" },
  { value: "*", label: "全部事件", hint: "所有 outbox 主题" },
] as const;

const statusBadge: Record<string, string> = {
  active: "bg-emerald-100 text-emerald-700",
  disabled: "bg-ink/10 text-ink/60",
  failed: "bg-red-100 text-red-700",
};

type WebhooksManagerProps = {
  tenantId: string;
  projects: SettingsProject[];
  webhooks: WebhookSubscription[];
};

/**
 * Webhook subscription administration (PRD §2.2 P1): create topic-filtered
 * subscriptions and revoke them. The signing secret is returned only in the
 * creation response and shown here once.
 */
export function WebhooksManager({ tenantId, projects, webhooks }: WebhooksManagerProps) {
  const [list, setList] = useState(webhooks);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [projectId, setProjectId] = useState("");
  const [topics, setTopics] = useState<string[]>(["action.*"]);
  const [customTopic, setCustomTopic] = useState("");

  async function refresh() {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/webhooks`, {
      cache: "no-store",
    });
    if (response.ok) {
      const payload = (await response.json()) as { webhooks: WebhookSubscription[] };
      setList(payload.webhooks);
    }
  }

  function toggleTopic(value: string) {
    setTopics((current) =>
      current.includes(value) ? current.filter((item) => item !== value) : [...current, value],
    );
  }

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    const allTopics = Array.from(
      new Set([
        ...topics,
        ...customTopic
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean),
      ]),
    );
    let failure: { code: string; message: string } | null = null;
    let secret: string | null = null;
    try {
      const response = await fetch(`/api/backend/v1/tenants/${tenantId}/webhooks`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: name.trim(),
          url: url.trim(),
          topics: allTopics,
          projectId: projectId || undefined,
        }),
      });
      if (!response.ok) {
        let code = "HTTP_ERROR";
        let message = `请求失败（HTTP ${response.status}）`;
        try {
          const payload = (await response.json()) as { error?: { code?: string; message?: string } };
          if (payload.error?.code) {
            code = payload.error.code;
            message = payload.error.message ?? message;
          }
        } catch {
          // keep defaults
        }
        failure = { code, message };
      } else {
        const payload = (await response.json()) as { secret: string };
        secret = payload.secret;
      }
    } catch {
      failure = { code: "NETWORK_ERROR", message: "网络错误" };
    }
    setBusy(false);
    if (failure !== null) {
      setError(`创建失败：${failure.message}（${failure.code}）`);
      return;
    }
    setNotice(
      `订阅已创建。签名密钥只显示这一次，请立即保存到接收端：${secret ?? ""}`,
    );
    setName("");
    setUrl("");
    setCustomTopic("");
    await refresh();
  }

  async function revoke(subscription: WebhookSubscription) {
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPost(
      `v1/tenants/${tenantId}/webhooks/${subscription.id}/revoke`,
      {},
    );
    setBusy(false);
    if (!result.ok) {
      setError(`停用失败：${result.failure.message}（${result.failure.code}）`);
      await refresh();
      return;
    }
    setNotice(`已停用 ${subscription.name}，后续事件不再投递。`);
    await refresh();
  }

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <div>
          <h2 className="text-sm font-semibold">创建 Webhook 订阅</h2>
          <p className="mt-1 text-xs text-ink/50">
            平台把匹配的 outbox 事件推送到你的接收端。仅允许公网 http(s) 地址；每笔投递使用订阅专属密钥做
            <span className="font-mono"> HMAC-SHA256 </span>
            签名（<span className="font-mono">X-ODP-Signature</span>），失败自动重试。
          </p>
        </div>
        <form onSubmit={create} className="flex flex-col gap-4">
          <div className="flex flex-wrap items-end gap-3">
            <label className="block text-xs font-semibold text-ink/70">
              名称
              <input
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="erp-events"
                className="mt-1 block w-48 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block text-xs font-semibold text-ink/70">
              接收端 URL
              <input
                type="url"
                required
                value={url}
                onChange={(event) => setUrl(event.target.value)}
                placeholder="https://erp.example.com/hooks/odp"
                className="mt-1 block w-80 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block text-xs font-semibold text-ink/70">
              项目范围
              <select
                value={projectId}
                onChange={(event) => setProjectId(event.target.value)}
                className="mt-1 block w-48 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent"
              >
                <option value="">全部项目</option>
                {projects.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <fieldset className="flex flex-wrap gap-2">
            <legend className="mb-1 text-xs font-semibold text-ink/70">订阅主题</legend>
            {TOPIC_OPTIONS.map((topic) => (
              <label
                key={topic.value}
                className={`flex cursor-pointer items-start gap-2 rounded-xl border px-3 py-2 text-xs transition ${
                  topics.includes(topic.value)
                    ? "border-accent bg-accent/10"
                    : "border-ink/10 bg-white hover:border-ink/25"
                }`}
              >
                <input
                  type="checkbox"
                  checked={topics.includes(topic.value)}
                  onChange={() => toggleTopic(topic.value)}
                  className="mt-0.5"
                />
                <span>
                  <span className="block font-semibold">{topic.label}</span>
                  <span className="block font-mono text-[10px] text-ink/45">{topic.value}</span>
                  <span className="block text-ink/45">{topic.hint}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <label className="block text-xs font-semibold text-ink/70">
            自定义主题（逗号分隔，可选）
            <input
              value={customTopic}
              onChange={(event) => setCustomTopic(event.target.value)}
              placeholder="object.updated, custom.topic"
              className="mt-1 block w-full max-w-xl rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <div>
            <button
              type="submit"
              disabled={busy || allTopicCount(topics, customTopic) === 0}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
            >
              创建订阅
            </button>
          </div>
        </form>
        {notice ? (
          <p className="break-all rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">
            {notice}
          </p>
        ) : null}
        {error ? (
          <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">
            {error}
          </p>
        ) : null}
      </section>

      <section className="flex flex-col gap-3 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">订阅列表</h2>
        <ul className="flex flex-col divide-y divide-ink/5">
          {list.map((subscription) => (
            <li key={subscription.id} className="flex flex-col gap-2 py-3 text-sm md:flex-row md:items-center">
              <div className="min-w-48">
                <div className="font-medium">{subscription.name}</div>
                <div className="break-all font-mono text-xs text-ink/50">{subscription.url}</div>
              </div>
              <div className="flex flex-wrap gap-1">
                {subscription.topics.map((topic) => (
                  <span
                    key={topic}
                    className="rounded-full bg-ink/5 px-2 py-0.5 font-mono text-[11px] text-ink/60"
                  >
                    {topic}
                  </span>
                ))}
              </div>
              <div className="text-xs text-ink/50">
                密钥 <span className="font-mono">{subscription.secretMasked}</span>
              </div>
              <div className="text-xs text-ink/50">
                失败 {subscription.failureCount} 次
                {subscription.lastDeliveredAt
                  ? ` · 最近投递 ${new Date(subscription.lastDeliveredAt).toLocaleString()}`
                  : ""}
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  statusBadge[subscription.status] ?? "bg-ink/10 text-ink/60"
                }`}
              >
                {subscription.status}
              </span>
              {subscription.status === "active" ? (
                <button
                  type="button"
                  onClick={() => revoke(subscription)}
                  disabled={busy}
                  className="rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50 md:ml-auto"
                >
                  停用
                </button>
              ) : (
                <span className="text-xs text-ink/40 md:ml-auto">—</span>
              )}
            </li>
          ))}
          {list.length === 0 ? (
            <li className="py-3 text-sm text-ink/50">还没有 Webhook 订阅。</li>
          ) : null}
        </ul>
      </section>
    </div>
  );
}

function allTopicCount(topics: string[], custom: string): number {
  return new Set([
    ...topics,
    ...custom
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean),
  ]).size;
}
