"use client";

import { useCallback, useEffect, useState } from "react";

import { apiDelete, apiPost } from "@/components/settings/settings-client";
import type { ScimToken } from "@/lib/settings";

/** Tenant SCIM token administration (P1-7b). */
export function ScimTokenManager({
  tenantId,
  tokens,
}: {
  tenantId: string;
  tokens: ScimToken[];
}) {
  const [items, setItems] = useState(tokens);
  const [name, setName] = useState("");
  const [rawToken, setRawToken] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/scim-tokens`, {
      cache: "no-store",
    });
    if (response.ok) {
      const payload = (await response.json()) as { items: ScimToken[] };
      setItems(payload.items);
    }
  }, [tenantId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/scim-tokens`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    setBusy(false);
    if (!response.ok) {
      setError(`创建失败（HTTP ${response.status}）`);
      return;
    }
    const created = (await response.json()) as ScimToken & { token?: string };
    setRawToken(created.token ?? null);
    await load();
    setName("");
  }

  async function revoke(id: string) {
    setBusy(true);
    setError(null);
    const result = await apiDelete(`v1/tenants/${tenantId}/scim-tokens/${id}`);
    setBusy(false);
    if (!result.ok) {
      setError(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    await load();
  }

  return (
    <section className="mt-6 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">SCIM 供给令牌</h2>
      <p className="mt-1 text-xs leading-5 text-ink/50">
        身份提供方使用租户级 Bearer 令牌调用 <span className="font-mono">/scim/v2/Users</span>
        。令牌只以 SHA-256 摘要存储，明文仅在创建响应中出现一次。
      </p>
      {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}
      {rawToken ? (
        <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          请立即保存：<span className="font-mono break-all">{rawToken}</span>
        </p>
      ) : null}
      <form onSubmit={create} className="mt-4 flex flex-wrap gap-2">
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="令牌名称，例如 Okta SCIM"
          className="rounded-lg border border-ink/10 px-3 py-2 text-sm"
        />
        <button
          type="submit"
          disabled={busy || !name.trim()}
          className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
        >
          {busy ? "处理中…" : "创建令牌"}
        </button>
      </form>
      <div className="mt-4 space-y-2">
        {items.length === 0 ? (
          <p className="text-sm text-ink/50">还没有 SCIM 令牌。</p>
        ) : (
          items.map((token) => (
            <div
              key={token.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-ink/10 px-4 py-3 text-xs"
            >
              <div>
                <p className="font-semibold">{token.name}</p>
                <p className="mt-1 font-mono text-[11px] text-ink/45">{token.prefix}…</p>
              </div>
              <div className="flex items-center gap-3">
                <span className={token.revokedAt ? "text-rose-700" : "text-emerald-700"}>
                  {token.revokedAt ? "已撤销" : "有效"}
                </span>
                {!token.revokedAt ? (
                  <button
                    type="button"
                    onClick={() => void revoke(token.id)}
                    disabled={busy}
                    className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 font-semibold text-rose-700 disabled:opacity-40"
                  >
                    撤销
                  </button>
                ) : null}
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
