import Link from "next/link";

import { AuthCard } from "@/components/auth/AuthCard";
import { RegisterForm } from "@/components/auth/AuthForms";

export const metadata = { title: "注册 · ODP Core" };

export default function RegisterPage() {
  return (
    <AuthCard
      title="创建账号"
      subtitle="注册即创建组织（租户）与默认项目，随后进入 onboarding 向导。"
      footer={
        <p>
          已有账号？{" "}
          <Link className="font-medium text-accent hover:underline" href="/login">
            直接登录
          </Link>
        </p>
      }
    >
      <RegisterForm />
    </AuthCard>
  );
}
