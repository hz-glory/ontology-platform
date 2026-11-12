import { AuthCard } from "@/components/auth/AuthCard";
import { AcceptInviteForm } from "@/components/auth/AuthForms";

export const metadata = { title: "接受邀请 · ODP Core" };

type PageProps = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function AcceptInvitePage({ searchParams }: PageProps) {
  const params = await searchParams;
  const raw = params.token;
  const token = Array.isArray(raw) ? raw[0] : (raw ?? "");

  return (
    <AuthCard
      title="接受邀请"
      subtitle="粘贴邀请邮件中的令牌，设置密码后加入组织（邀请链接 7 天有效）。"
    >
      <AcceptInviteForm initialToken={token} />
    </AuthCard>
  );
}
