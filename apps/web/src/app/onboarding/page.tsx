import { AuthCard } from "@/components/auth/AuthCard";
import { OnboardingWizard } from "@/components/auth/OnboardingWizard";

export const metadata = { title: "Onboarding · ODP Core" };

export const dynamic = "force-dynamic";

export default function OnboardingPage() {
  return (
    <AuthCard
      title="开始使用"
      subtitle="四步完成初始化：确认租户信息 → 创建项目（选模板）→ 建第一个对象类型 → 发布本体进入工作台。"
    >
      <OnboardingWizard />
    </AuthCard>
  );
}
