import { AuthCard } from "@/components/auth/AuthCard";
import { ForgotPasswordForm } from "@/components/auth/AuthForms";

export const metadata = { title: "忘记密码 · ODP Core" };

export default function ForgotPasswordPage() {
  return (
    <AuthCard
      title="忘记密码"
      subtitle="输入注册邮箱，我们会发送密码重置链接（7×24 有效期为后端配置决定）。"
    >
      <ForgotPasswordForm />
    </AuthCard>
  );
}
