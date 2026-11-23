"use client";

import { useCallback, useEffect, useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import type { SettingsWebhookDelivery, WebhookSubscription } from "@/lib/settings";

type DeliveryPage = {
  items: SettingsWebhookDelivery[];
  total: number;
  limit: number;
  offset: number;
};

const STATUS_TONE: Record<string, string> = {
  succeeded: "bg-emerald-100 text-emerald-700",
  pending: "bg-amber-100 text-amber-800",
  failed: "bg-rose-100 text-rose-700",
};

/** Webhook delivery log with DLQ filter and retry for failed deliveries. */
export function WebhookDeliveryLog({
  tenantId,
  webhooks,
}: {
  tenantId: string;
  webhooks: WebhookSubscription[];
}) {
  const [status, setStatus] = useState("");
  const [dlq, setDlq] = useState(false);
  const [subscriptionId, setSubscriptionId] = useState("");
  const [page, setPage] = useState<DeliveryPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const params = new URLSearchParams({ limit: "50", offset: "0" });
    if (dlq) params.set("dlq", "true");
    else if (status) params.set("status", status);
    if (subscriptionId) params.set("subscriptionId", subscriptionId);
    const response = await fetch(
      `/api/backend/v1/tenants/${tenantId}/webhook-deliveries?${params.toString()}`,
      { cache: "no-store" },
    );
    if (!response.ok) {
      setError(`加载投递日志失败（HTTP ${response.status}）`);
      return;
    }
    setPage((await response.json()) as DeliveryPage);
  }, [tenantId, status, dlq, subscriptionId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function retry(id: string) {
    setBusy(id);
    setError(null);
    const result = await apiPost(
      `v1/tenants/${tenantId}/webhook-deliveries/${id}/retry`,
      {},
    );
    setBusy(null);
    if (!result.ok) {
      setError(`重试失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    await load();
  }

  return (
    <section className="mt-8 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">投递日志与死信队列</h2>
          <p className="mt-1 text-xs leading-5 text-ink/50">
            Webhook 签名投递的每次尝试都会留痕；失败 5 次后进入死信队列，可在此重试（要求订阅仍启用）。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={subscriptionId}
            onChange={(event) => setSubscriptionId(event.target.value)}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
          >
            <option value="">全部订阅</option>
            {webhooks.map((hook) => (
              <option key={hook.id} value={hook.id}>
                {hook.name}
              </option>
            ))}
          </select>
          <select
            value={dlq ? "dlq" : status}
            onChange={(event) => {
              if (event.target.value === "dlq") {
                setDlq(true);
                setStatus("");
              } else {
                setDlq(false);
                setStatus(event.target.value);
              }
            }}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs"
          >
            <option value="">全部状态</option>
            <option value="pending">待投递</option>
            <option value="succeeded">已成功</option>
            <option value="failed">失败</option>
            <option value="dlq">死信队列</option>
          </select>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg border border-ink/10 px-3 py-1.5 text-xs font-semibold hover:bg-ink/5"
          >
            刷新
          </button>
        </div>
      </div>

      {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}

      {page ? (
        <>
          <p className="mt-4 text-xs text-ink/45">共 {page.total} 条投递记录</p>
          {page.items.length === 0 ? (
            <p className="mt-4 text-sm text-ink/50">当前筛选下没有投递记录。</p>
          ) : (
            <div className="mt-3 overflow-x-auto">
              <table className="w-full min-w-[900px] text-left text-xs">
                <thead className="border-b border-ink/10 text-ink/45">
                  <tr>
                    <th className="py-2 pr-3">时间</th>
                    <th className="py-2 pr-3">订阅</th>
                    <th className="py-2 pr-3">主题</th>
                    <th className="py-2 pr-3">状态</th>
                    <th className="py-2 pr-3">尝试</th>
                    <th className="py-2 pr-3">响应 / 错误</th>
                    <th className="py-2">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {page.items.map((item) => (
                    <tr key={item.id} className="border-b border-ink/5 align-top">
                      <td className="py-2 pr-3 font-mono text-[11px]">
                        {new Date(item.createdAt).toISOString().replace("T", " ").slice(0, 16)}
                      </td>
                      <td className="py-2 pr-3">{item.subscriptionName}</td>
                      <td className="py-2 pr-3 font-mono text-[11px]">{item.topic}</td>
                      <td className="py-2 pr-3">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[11px] ${
                            STATUS_TONE[item.status] ?? "bg-ink/5 text-ink/60"
                          }`}
                        >
                          {item.status}
                          {item.dlq ? " · DLQ" : ""}
                        </span>
                      </td>
                      <td className="py-2 pr-3">{item.attempts}</td>
                      <td className="py-2 pr-3 text-ink/55">
                        {item.responseStatus ? `HTTP ${item.responseStatus}` : item.lastError ?? "—"}
                      </td>
                      <td className="py-2">
                        {item.status === "failed" ? (
                          <button
                            type="button"
                            onClick={() => void retry(item.id)}
                            disabled={busy === item.id}
                            className="rounded-lg border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] font-semibold text-amber-800 disabled:opacity-40"
                          >
                            {busy === item.id ? "重试中…" : "重试"}
                          </button>
                        ) : (
                          <span className="text-ink/30">—</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : null}
    </section>
  );
}
