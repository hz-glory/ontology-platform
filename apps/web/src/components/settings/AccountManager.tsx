"use client";

import { useState } from "react";

import type { AccountSession } from "@/lib/settings";
import { apiDelete, apiPatch } from "@/components/settings/settings-client";

type AccountManagerProps = {
  profile: {
    id: string;
    email: string;
    displayName: string | null;
    status: string;
    emailVerifiedAt: string | null;
  };
  sessions: AccountSession[];
};

/**
 * Account settings (E4-T9): display name update and session list with
 * per-session revoke (current session revoke also clears the cookie via the
 * auth BFF logout).
 */
export function AccountManager({ profile, sessions }: AccountManagerProps) {
  const [name, setName] = useState(profile.displayName ?? "");
  const [saved, setSaved] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sessionList, setSessionList] = useState(sessions);

  async function refreshSessions() {
    const response = await fetch("/api/auth/me", { cache: "no-store" });
    if (response.ok) {
      const sessionsResponse = await fetch("/api/backend/v1/auth/me/sessions", { cache: "no-store" });
      if (sessionsResponse.ok) {
        setSessionList((await sessionsResponse.json()) as AccountSession[]);
      }
    }
  }

  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(null);
    const result = await apiPatch("v1/auth/me", { display_name: name.trim() || null });
    setBusy(false);
    if (!result.ok) {
      setError(`保存失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setSaved("资料已更新。");
  }

  async function revoke(session: AccountSession) {
    setBusy(true);
    setError(null);
    setSaved(null);
    const result = await apiDelete(`v1/auth/me/sessions/${session.id}`);
    setBusy(false);
    if (!result.ok) {
      setError(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      await refreshSessions();
      return;
    }
    setSaved(`会话已撤销（${session.userAgent ?? "未知设备"}）。被撤销会话的刷新令牌立即失效。`);
    await refreshSessions();
  }

  return (
    <div className="flex flex-col gap-6">
      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">资料</h2>
        <p className="text-xs text-ink/50">
          {profile.email}
          {profile.emailVerifiedAt ? " · 邮箱已验证" : " · 邮箱未验证"}
          {" · "}
          {profile.status}
        </p>
        <form onSubmit={saveProfile} className="flex flex-wrap items-end gap-3">
          <label className="block text-xs font-semibold text-ink/70">
            显示名称
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              className="mt-1 block w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
          >
            保存
          </button>
        </form>
        {saved ? (
          <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{saved}</p>
        ) : null}
        {error ? (
          <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
        ) : null}
      </section>

      <section className="flex flex-col gap-3 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">会话</h2>
        <p className="text-xs text-ink/50">
          列出当前账号在所有租户下的活跃会话；撤销后该会话的 refresh token 立即失效。
        </p>
        <ul className="flex flex-col divide-y divide-ink/5">
          {sessionList.map((session) => (
            <li key={session.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
              <div className="min-w-48">
                <div className="font-medium">{session.userAgent ?? "未知设备"}</div>
                <div className="text-xs text-ink/50">
                  创建 {new Date(session.createdAt).toLocaleString()}
                  {session.lastIp ? ` · IP ${session.lastIp}` : ""}
                </div>
              </div>
              <div className="text-xs text-ink/50">
                最近活跃：{session.lastSeenAt ? new Date(session.lastSeenAt).toLocaleString() : "—"}
                {" · 过期 "}
                {new Date(session.expiresAt).toLocaleDateString()}
              </div>
              <button
                type="button"
                onClick={() => revoke(session)}
                disabled={busy}
                className="ml-auto rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
              >
                撤销
              </button>
            </li>
          ))}
          {sessionList.length === 0 ? (
            <li className="py-3 text-sm text-ink/50">没有活跃会话。</li>
          ) : null}
        </ul>
      </section>
    </div>
  );
}
