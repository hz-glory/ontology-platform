import Link from "next/link";

import { AuthCard } from "@/components/auth/AuthCard";
import { VerifyEmailForm } from "@/components/auth/AuthForms";

export const metadata = { title: "验证邮箱 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function VerifyEmailPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const raw = params.token;
  const token = Array.isArray(raw) ? raw[0] : (raw ?? "");

  return (
    <AuthCard
      title="验证邮箱"
      subtitle="粘贴验证邮件中的令牌以确认邮箱归属。开发环境下邮件内容打印在 API 服务控制台。"
      footer={
        <p>
          验证遇到问题？{" "}
          <Link className="font-medium text-accent hover:underline" href="/login">
            返回登录
          </Link>
        </p>
      }
    >
      <VerifyEmailForm initialToken={token} />
    </AuthCard>
  );
}
