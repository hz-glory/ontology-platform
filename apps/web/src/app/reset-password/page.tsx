import { AuthCard } from "@/components/auth/AuthCard";
import { ResetPasswordForm } from "@/components/auth/AuthForms";

export const metadata = { title: "重置密码 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function ResetPasswordPage({ searchParams }: PageProps) {
  const params = await searchParams;
  const raw = params.token;
  const token = Array.isArray(raw) ? raw[0] : (raw ?? "");

  return (
    <AuthCard
      title="重置密码"
      subtitle="粘贴重置邮件中的令牌并设置新密码（至少 12 位）。"
    >
      <ResetPasswordForm initialToken={token} />
    </AuthCard>
  );
}
