"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import type { AccountSession, MfaStatus, OidcIdentity } from "@/lib/settings";
import { apiDelete, apiPatch } from "@/components/settings/settings-client";

type Profile = {
  id: string;
  email: string;
  displayName: string | null;
  status: string;
  emailVerifiedAt: string | null;
  mfaEnabled: boolean;
  oidcLinked: boolean;
};

type AccountManagerProps = {
  profile: Profile;
  sessions: AccountSession[];
  mfaStatus: MfaStatus;
  oidcIdentities: OidcIdentity[];
  oidcEnabled: boolean;
};

type AuthResult<T> = { ok: true; data: T } | { ok: false; message: string };

async function postAuth<T>(action: string, body: unknown): Promise<AuthResult<T>> {
  const response = await fetch(`/api/auth/${action}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 204) {
    return { ok: true, data: undefined as T };
  }
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = payload as { error?: { message?: string; code?: string } };
    return {
      ok: false,
      message: `${error.error?.message ?? "请求失败"}${error.error?.code ? `（${error.error.code}）` : ""}`,
    };
  }
  return { ok: true, data: payload as T };
}

/** Account settings: profile, password, TOTP MFA, OIDC bindings, sessions. */
export function AccountManager({
  profile,
  sessions,
  mfaStatus,
  oidcIdentities,
  oidcEnabled,
}: AccountManagerProps) {
  const router = useRouter();
  const [name, setName] = useState(profile.displayName ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [sessionList, setSessionList] = useState(sessions);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");

  const [mfa, setMfa] = useState(mfaStatus);
  const [setup, setSetup] = useState<{ secret: string; otpauthUri: string } | null>(null);
  const [enrollCode, setEnrollCode] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [identities, setIdentities] = useState(oidcIdentities);
  const [idToken, setIdToken] = useState("");

  function notice(text: string) {
    setMessage(text);
    setError(null);
  }

  function fail(text: string) {
    setError(text);
    setMessage(null);
  }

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
    setMessage(null);
    const result = await apiPatch("v1/auth/me", { display_name: name.trim() || null });
    setBusy(false);
    if (!result.ok) {
      fail(`保存失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    notice("资料已更新。");
    router.refresh();
  }

  async function savePassword(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<void>("change-password", {
      currentPassword,
      newPassword,
    });
    setBusy(false);
    if (!result.ok) {
      fail(`修改失败：${result.message}`);
      return;
    }
    setCurrentPassword("");
    setNewPassword("");
    notice("密码已更新。其他设备的登录态保持不变，建议定期撤销陌生会话。");
  }

  async function startMfa() {
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<{ secret: string; otpauthUri: string }>("mfa/setup", {});
    setBusy(false);
    if (!result.ok) {
      fail(`初始化失败：${result.message}`);
      return;
    }
    setSetup(result.data);
    notice("请用验证器 App 扫描二维码或手动输入密钥，然后填写 6 位验证码完成启用。");
  }

  async function enableMfa(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<{ recoveryCodes: string[] }>("mfa/enable", {
      code: enrollCode.trim(),
    });
    setBusy(false);
    if (!result.ok) {
      fail(`启用失败：${result.message}`);
      return;
    }
    setMfa({ enabled: true, recoveryCodesRemaining: result.data.recoveryCodes.length });
    setSetup(null);
    setEnrollCode("");
    setRecoveryCodes(result.data.recoveryCodes);
    notice("MFA 已启用。请立即保存恢复码——它们只显示这一次。");
    router.refresh();
  }

  async function disableMfa(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<void>("mfa/disable", { code: mfaCode.trim().toUpperCase() });
    setBusy(false);
    if (!result.ok) {
      fail(`关闭失败：${result.message}`);
      return;
    }
    setMfa({ enabled: false, recoveryCodesRemaining: 0 });
    setMfaCode("");
    notice("MFA 已关闭。");
    router.refresh();
  }

  async function regenerateCodes(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<{ recoveryCodes: string[] }>("mfa/recovery-codes", {
      code: mfaCode.trim().toUpperCase(),
    });
    setBusy(false);
    if (!result.ok) {
      fail(`重新生成失败：${result.message}`);
      return;
    }
    setMfa((current) => ({ ...current, recoveryCodesRemaining: result.data.recoveryCodes.length }));
    setRecoveryCodes(result.data.recoveryCodes);
    setMfaCode("");
    notice("新恢复码已生成，旧的立即失效；请立即保存，只显示这一次。");
  }

  async function bindOidc(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await postAuth<void>("oidc/bind", { idToken: idToken.trim() });
    setBusy(false);
    if (!result.ok) {
      fail(`绑定失败：${result.message}`);
      return;
    }
    setIdToken("");
    notice("OIDC 身份已绑定（IdP 邮箱必须与当前账号一致）。");
    const refreshed = await fetch("/api/auth/oidc/identities", { cache: "no-store" });
    if (refreshed.ok) {
      setIdentities((await refreshed.json()) as OidcIdentity[]);
    }
    router.refresh();
  }

  async function revoke(session: AccountSession) {
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await apiDelete(`v1/auth/me/sessions/${session.id}`);
    setBusy(false);
    if (!result.ok) {
      fail(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      await refreshSessions();
      return;
    }
    notice(`会话已撤销（${session.userAgent ?? "未知设备"}）。该会话的刷新令牌立即失效。`);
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
          <button type="submit" disabled={busy} className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50">
            保存
          </button>
        </form>
      </section>

      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">修改密码</h2>
        <p className="text-xs text-ink/50">需要当前密码；新密码至少 12 位。</p>
        <form onSubmit={savePassword} className="grid gap-3 sm:grid-cols-3">
          <label className="block text-xs font-semibold text-ink/70">
            当前密码
            <input type="password" autoComplete="current-password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} className="mt-1 block w-full rounded-lg border border-ink/15 px-3 py-2 text-sm" />
          </label>
          <label className="block text-xs font-semibold text-ink/70">
            新密码
            <input type="password" autoComplete="new-password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} className="mt-1 block w-full rounded-lg border border-ink/15 px-3 py-2 text-sm" />
          </label>
          <div className="flex items-end">
            <button type="submit" disabled={busy || !currentPassword || !newPassword} className="rounded-lg border border-ink/15 px-4 py-2 text-sm font-semibold hover:bg-ink/5 disabled:opacity-50">
              更新密码
            </button>
          </div>
        </form>
      </section>

      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-sm font-semibold">双因素认证（TOTP）</h2>
          <span className={`rounded-full px-2.5 py-1 text-xs ${mfa.enabled ? "bg-emerald-50 text-emerald-700" : "bg-ink/5 text-ink/50"}`}>
            {mfa.enabled ? "已启用" : "未启用"}
          </span>
        </div>
        {mfa.enabled ? (
          <>
            <p className="text-xs text-ink/50">
              剩余恢复码：{mfa.recoveryCodesRemaining} 个。恢复码可代替 6 位验证码登录一次。
            </p>
            <div className="flex flex-wrap items-end gap-3">
              <label className="block text-xs font-semibold text-ink/70">
                当前 6 位验证码或恢复码
                <input value={mfaCode} onChange={(event) => setMfaCode(event.target.value)} placeholder="000000 或 XXXXX-XXXXX" className="mt-1 block w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm" />
              </label>
              <button type="button" onClick={regenerateCodes} disabled={busy || !mfaCode} className="rounded-lg border border-ink/15 px-3 py-2 text-xs font-semibold hover:bg-ink/5 disabled:opacity-50">
                重新生成恢复码
              </button>
              <button type="button" onClick={disableMfa} disabled={busy || !mfaCode} className="rounded-lg border border-red-200 px-3 py-2 text-xs font-semibold text-red-600 hover:bg-red-50 disabled:opacity-50">
                关闭 MFA
              </button>
            </div>
          </>
        ) : setup ? (
          <form onSubmit={enableMfa} className="flex flex-col gap-3">
            <p className="text-xs leading-6 text-ink/60">
              在验证器 App（Google Authenticator / 1Password 等）中添加以下密钥，或导入 URI：
            </p>
            <code className="block break-all rounded-lg bg-ink/5 px-3 py-2 text-xs">{setup.secret}</code>
            <code className="block break-all rounded-lg bg-ink/5 px-3 py-2 text-xs">{setup.otpauthUri}</code>
            <div className="flex flex-wrap items-end gap-3">
              <label className="block text-xs font-semibold text-ink/70">
                验证器上的 6 位验证码
                <input value={enrollCode} onChange={(event) => setEnrollCode(event.target.value)} maxLength={6} className="mt-1 block w-48 rounded-lg border border-ink/15 px-3 py-2 text-sm" />
              </label>
              <button type="submit" disabled={busy || enrollCode.length !== 6} className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
                确认启用
              </button>
            </div>
          </form>
        ) : (
          <div>
            <p className="mb-3 text-xs leading-6 text-ink/60">
              启用后，登录需要密码 + 验证器验证码；同时生成 10 个一次性恢复码。
            </p>
            <button type="button" onClick={startMfa} disabled={busy} className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
              启用 MFA
            </button>
          </div>
        )}
        {recoveryCodes.length > 0 ? (
          <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-6 text-amber-900">
            <p className="font-semibold">请立即保存这些恢复码（仅显示一次）：</p>
            <div className="mt-1 grid grid-cols-2 gap-1 font-mono sm:grid-cols-5">
              {recoveryCodes.map((code) => <span key={code}>{code}</span>)}
            </div>
            <button type="button" onClick={() => setRecoveryCodes([])} className="mt-2 rounded border border-amber-300 px-2 py-1">我已保存</button>
          </div>
        ) : null}
      </section>

      <section className="flex flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
        <h2 className="text-sm font-semibold">OIDC 登录方式</h2>
        {oidcEnabled ? (
          <>
            <p className="text-xs text-ink/50">
              已绑定 {identities.length} 个外部身份。绑定的 IdP 邮箱必须与当前账号邮箱一致。
            </p>
            {identities.map((identity) => (
              <div key={identity.id} className="rounded-lg border border-ink/10 px-3 py-2 text-xs">
                <span className="font-medium">{identity.issuer}</span>
                <span className="ml-2 text-ink/50">subject {identity.subject}</span>
              </div>
            ))}
            <form onSubmit={bindOidc} className="flex flex-wrap items-end gap-3">
              <label className="block flex-1 text-xs font-semibold text-ink/70">
                IdP 签发的 ID Token（JWT）
                <textarea value={idToken} onChange={(event) => setIdToken(event.target.value)} rows={2} className="mt-1 block w-full rounded-lg border border-ink/15 px-3 py-2 font-mono text-xs" placeholder="eyJ..." />
              </label>
              <button type="submit" disabled={busy || idToken.trim().length < 16} className="rounded-lg border border-ink/15 px-4 py-2 text-xs font-semibold hover:bg-ink/5 disabled:opacity-50">
                绑定身份
              </button>
            </form>
          </>
        ) : (
          <p className="text-xs leading-6 text-ink/60">
            当前部署未配置 OIDC 提供方；配置 `OIDC_*` 环境变量后即可在此绑定企业登录方式。
          </p>
        )}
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
              <button type="button" onClick={() => revoke(session)} disabled={busy} className="ml-auto rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50">
                撤销
              </button>
            </li>
          ))}
          {sessionList.length === 0 ? (
            <li className="py-3 text-sm text-ink/50">没有活跃会话。</li>
          ) : null}
        </ul>
      </section>

      {message ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{message}</p>
      ) : null}
      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
      ) : null}
    </div>
  );
}
