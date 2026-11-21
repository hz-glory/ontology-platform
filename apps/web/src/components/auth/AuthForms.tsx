"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import {
  authButtonClass,
  authErrorClass,
  authInputClass,
  authLabelClass,
} from "@/components/auth/AuthCard";
import { errorMessage, postJson } from "@/components/auth/auth-client";

export function LoginForm({ next }: { next?: string }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [challengeToken, setChallengeToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [recoveryCode, setRecoveryCode] = useState("");

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/login", { email, password });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "登录失败，请稍后重试"));
      return;
    }
    const result = payload as { mfaRequired?: boolean; challengeToken?: string };
    if (result.mfaRequired && result.challengeToken) {
      setChallengeToken(result.challengeToken);
      return;
    }
    router.replace(next && next.startsWith("/") ? next : "/");
    router.refresh();
  }

  async function verify(event: React.FormEvent) {
    event.preventDefault();
    if (!challengeToken) {
      return;
    }
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/mfa/verify", {
      challengeToken,
      code: recoveryCode.trim() ? undefined : code.trim() || undefined,
      recoveryCode: recoveryCode.trim() || undefined,
    });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "验证码错误或已过期，请重试"));
      return;
    }
    router.replace(next && next.startsWith("/") ? next : "/");
    router.refresh();
  }

  if (challengeToken) {
    return (
      <form onSubmit={verify} className="flex flex-col gap-4">
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">
          密码验证通过。请输入验证器 App 的 6 位验证码，或使用一个恢复码。
        </p>
        <label className={authLabelClass}>
          6 位验证码
          <input
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={6}
            className={authInputClass}
            value={code}
            onChange={(event) => setCode(event.target.value)}
          />
        </label>
        <label className={authLabelClass}>
          恢复码（可选，与验证码二选一）
          <input
            className={authInputClass}
            value={recoveryCode}
            onChange={(event) => setRecoveryCode(event.target.value)}
            placeholder="XXXXX-XXXXX"
          />
        </label>
        {error ? <p className={authErrorClass}>{error}</p> : null}
        <button type="submit" disabled={busy || (!code && !recoveryCode)} className={authButtonClass}>
          {busy ? "验证中…" : "验证并登录"}
        </button>
        <button type="button" onClick={() => { setChallengeToken(null); setCode(""); setRecoveryCode(""); }} className="text-center text-xs text-ink/50 hover:text-ink">
          返回密码登录
        </button>
      </form>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        邮箱
        <input
          type="email"
          required
          autoComplete="email"
          className={authInputClass}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        密码
        <input
          type="password"
          required
          autoComplete="current-password"
          className={authInputClass}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "登录中…" : "登录"}
      </button>
      <div className="flex justify-between text-xs text-ink/50">
        <a className="hover:text-ink" href="/forgot-password">
          忘记密码？
        </a>
        <a className="hover:text-ink" href="/register">
          注册新账号
        </a>
      </div>
    </form>
  );
}

export function RegisterForm() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tenantName, setTenantName] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/register", {
      email,
      password,
      tenant_name: tenantName,
      display_name: displayName || undefined,
    });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "注册失败，请稍后重试"));
      return;
    }
    router.replace("/onboarding");
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        工作邮箱
        <input
          type="email"
          required
          autoComplete="email"
          className={authInputClass}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        密码（至少 12 位）
        <input
          type="password"
          required
          minLength={12}
          autoComplete="new-password"
          className={authInputClass}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        组织名称
        <input
          required
          className={authInputClass}
          value={tenantName}
          onChange={(event) => setTenantName(event.target.value)}
          placeholder="例如：Acme 制造"
        />
      </label>
      <label className={authLabelClass}>
        显示名称（可选）
        <input
          className={authInputClass}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "注册中…" : "创建账号"}
      </button>
      <p className="text-xs text-ink/50">
        注册即创建组织并进入 onboarding 向导；已有账号？
        <a className="ml-1 hover:text-ink" href="/login">
          直接登录
        </a>
      </p>
    </form>
  );
}

export function VerifyEmailForm({ initialToken = "" }: { initialToken?: string }) {
  const [token, setToken] = useState(initialToken);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/verify-email", { token });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "验证失败，请检查链接"));
      return;
    }
    setDone(true);
  }

  if (done) {
    return (
      <div className="flex flex-col gap-3">
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">
          邮箱验证完成。现在可以回到工作台继续使用完整功能。
        </p>
        <a
          href="/onboarding"
          className="rounded-lg bg-ink px-4 py-2 text-center text-sm font-semibold text-white transition hover:bg-ink/85"
        >
          继续：完成租户初始化
        </a>
        <a
          href="/login"
          className="text-center text-xs text-ink/50 hover:text-ink"
        >
          已有会话？去登录
        </a>
      </div>
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        验证令牌（来自验证邮件）
        <textarea
          required
          rows={3}
          className={`${authInputClass} font-mono text-xs`}
          value={token}
          onChange={(event) => setToken(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "验证中…" : "验证邮箱"}
      </button>
    </form>
  );
}

export function ForgotPasswordForm() {
  const [email, setEmail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/forgot-password", { email });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "请求失败，请稍后重试"));
      return;
    }
    setDone(true);
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        注册邮箱
        <input
          type="email"
          required
          className={authInputClass}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      {done ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">
          如果该邮箱已注册，重置链接已发送（开发环境在 API 控制台日志查看）。
        </p>
      ) : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "发送中…" : "发送重置链接"}
      </button>
      <p className="text-xs text-ink/50">
        <a className="hover:text-ink" href="/login">
          返回登录
        </a>
      </p>
    </form>
  );
}

export function ResetPasswordForm({ initialToken = "" }: { initialToken?: string }) {
  const router = useRouter();
  const [token, setToken] = useState(initialToken);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/reset-password", {
      token,
      new_password: password,
    });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "重置失败，请检查链接"));
      return;
    }
    router.replace("/login");
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        重置令牌（来自重置邮件）
        <textarea
          required
          rows={3}
          className={`${authInputClass} font-mono text-xs`}
          value={token}
          onChange={(event) => setToken(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        新密码（至少 12 位）
        <input
          type="password"
          required
          minLength={12}
          autoComplete="new-password"
          className={authInputClass}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "重置中…" : "重置密码"}
      </button>
    </form>
  );
}

export function AcceptInviteForm({ initialToken = "" }: { initialToken?: string }) {
  const router = useRouter();
  const [token, setToken] = useState(initialToken);
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const { ok, payload } = await postJson("/api/auth/accept-invite", {
      token,
      password,
      display_name: displayName || undefined,
    });
    setBusy(false);
    if (!ok) {
      setError(errorMessage(payload, "接受邀请失败，请检查链接"));
      return;
    }
    router.replace("/");
    router.refresh();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <label className={authLabelClass}>
        邀请令牌（来自邀请邮件）
        <textarea
          required
          rows={3}
          className={`${authInputClass} font-mono text-xs`}
          value={token}
          onChange={(event) => setToken(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        设置密码（至少 12 位）
        <input
          type="password"
          required
          minLength={12}
          autoComplete="new-password"
          className={authInputClass}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
      </label>
      <label className={authLabelClass}>
        显示名称（可选）
        <input
          className={authInputClass}
          value={displayName}
          onChange={(event) => setDisplayName(event.target.value)}
        />
      </label>
      {error ? <p className={authErrorClass}>{error}</p> : null}
      <button type="submit" disabled={busy} className={authButtonClass}>
        {busy ? "处理中…" : "接受邀请并加入组织"}
      </button>
    </form>
  );
}
