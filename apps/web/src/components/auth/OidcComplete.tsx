"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { postJson } from "@/components/auth/auth-client";

/** Stable error codes surfaced by the backend OIDC callback (no raw IdP errors). */
const OIDC_ERRORS: Record<string, string> = {
  EMAIL_CONFLICT:
    "该邮箱已绑定一个 ODP 账号。为防止账号被静默接管，请用密码登录后，在「我的账号」中显式绑定该企业身份。",
  OIDC_EMAIL_UNAVAILABLE:
    "企业身份未返回已验证邮箱，无法自动创建账号；请联系管理员在账号设置中绑定。",
  OIDC_STATE_MISMATCH: "登录流程状态无效或已过期，请重新发起 OIDC 登录。",
  OIDC_EXCHANGE_FAILED: "与企业身份服务交换令牌失败，请稍后重试。",
  OIDC_IDENTITY_INVALID: "企业身份令牌校验失败，请联系管理员检查 IdP 配置。",
  OIDC_NOT_CONFIGURED: "本环境未启用 OIDC 登录。",
  ACCOUNT_DISABLED: "账号已被禁用，请联系管理员。",
};

type CompleteProps = { code: string | null; errorCode: string | null };

export function OidcComplete({ code, errorCode }: CompleteProps) {
  const router = useRouter();
  const [status, setStatus] = useState<"working" | "done" | "failed">(
    code ? "working" : "failed",
  );
  const [message, setMessage] = useState<string>(
    errorCode ? (OIDC_ERRORS[errorCode] ?? `登录失败（${errorCode}）`) : "",
  );
  // The code is single-use: guard against StrictMode double effect.
  const redeemed = useRef(false);

  useEffect(() => {
    if (!code || redeemed.current) {
      return;
    }
    redeemed.current = true;
    let cancelled = false;
    void (async () => {
      const { ok, payload } = await postJson("/api/auth/oidc/complete", { code });
      if (cancelled) {
        return;
      }
      if (!ok) {
        const failure = (payload as { error?: { code?: string; message?: string } }).error;
        const reason = failure?.code ?? "";
        setStatus("failed");
        setMessage(
          reason === "OIDC_LOGIN_CODE_INVALID"
            ? "登录交接码无效或已过期，请重新发起 OIDC 登录。"
            : `登录失败：${failure?.message ?? "未知错误"}（${reason}）`,
        );
        return;
      }
      setStatus("done");
      router.replace("/onboarding");
      router.refresh();
    })();
    return () => {
      cancelled = true;
    };
  }, [code, router]);

  if (status === "working") {
    return (
      <p className="rounded-xl border border-ink/10 bg-white px-4 py-6 text-center text-sm text-ink/60">
        正在完成登录…
      </p>
    );
  }
  if (status === "done") {
    return (
      <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-6 text-center text-sm text-emerald-700">
        登录成功，正在进入工作台…
      </p>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <p className="rounded-xl border border-red-200 bg-red-50 px-4 py-6 text-sm leading-6 text-red-700">
        {message || "登录失败。"}
      </p>
      <a
        href="/login"
        className="rounded-lg bg-ink px-4 py-2 text-center text-sm font-semibold text-white transition hover:bg-ink/85"
      >
        返回登录
      </a>
    </div>
  );
}
