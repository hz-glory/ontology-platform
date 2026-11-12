import Link from "next/link";

import { AuthCard } from "@/components/auth/AuthCard";
import { OidcComplete } from "@/components/auth/OidcComplete";

export const dynamic = "force-dynamic";

export const metadata = { title: "OIDC 登录 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

/**
 * Backend OIDC callback handoff (E4-T10): the API origin cannot set web
 * cookies, so it 302s here with a one-time code (or a stable error code).
 */
export default async function OidcCompletePage({ searchParams }: PageProps) {
  const params = await searchParams;
  const code = first(params.code) ?? null;
  const errorCode = first(params.error) ?? null;

  return (
    <AuthCard
      title="OIDC 登录"
      subtitle="正在与企业身份服务完成登录交接。"
      footer={
        <p>
          没有企业账号？{" "}
          <Link className="font-medium text-accent hover:underline" href="/login">
            用密码登录
          </Link>
        </p>
      }
    >
      <OidcComplete code={code} errorCode={errorCode} />
    </AuthCard>
  );
}
