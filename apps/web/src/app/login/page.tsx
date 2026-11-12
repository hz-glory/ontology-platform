import Link from "next/link";

import { AuthCard } from "@/components/auth/AuthCard";
import { LoginForm } from "@/components/auth/AuthForms";

export const metadata = { title: "登录 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function first(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

export default async function LoginPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const next = first(params.next);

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
      <LoginForm next={next} />
    </AuthCard>
  );
}
