import Link from "next/link";

import { SamlLoginButton } from "@/components/auth/SamlLoginButton";
import { AuthCard } from "@/components/auth/AuthCard";
import { LoginForm } from "@/components/auth/AuthForms";
import { apiBaseUrl, apiPublicBaseUrl } from "@/lib/api";

export const dynamic = "force-dynamic";

export const metadata = { title: "登录 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/** Probe the backend: the OIDC button appears only with an active provider. */
async function oidcEnabled(): Promise<boolean> {
  try {
    const response = await fetch(`${apiBaseUrl()}/api/v1/auth/oidc/status`, {
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) {
      return false;
    }
    return ((await response.json()) as { enabled?: boolean }).enabled === true;
  } catch {
    return false;
  }
}

export default async function LoginPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const next = first(params.next);
  const showOidc = await oidcEnabled();

  return (
    <AuthCard
      title="登录"
      subtitle="使用注册邮箱与密码进入工作台。"
      footer={
        <p>
          新用户？{" "}
          <Link className="font-medium text-accent hover:underline" href="/register">
            注册并创建组织
          </Link>
        </p>
      }
    >
      <div className="flex flex-col gap-4">
        <LoginForm next={next} />
        {showOidc ? (
          <>
            <div className="flex items-center gap-3 text-xs text-ink/40">
              <span className="h-px flex-1 bg-ink/10" />
              或
              <span className="h-px flex-1 bg-ink/10" />
            </div>
            <a
              href={`${apiPublicBaseUrl().replace(/\/$/, "")}/api/v1/auth/oidc/authorize`}
              className="flex items-center justify-center gap-2 rounded-lg border border-ink/15 px-4 py-2.5 text-sm font-semibold text-ink transition hover:bg-ink/5"
            >
              使用企业账号（OIDC）登录
            </a>
          </>
        ) : null}
        <div className="flex items-center gap-3 text-xs text-ink/40">
          <span className="h-px flex-1 bg-ink/10" />
          或
          <span className="h-px flex-1 bg-ink/10" />
        </div>
        <SamlLoginButton />
      </div>
    </AuthCard>
  );
}
