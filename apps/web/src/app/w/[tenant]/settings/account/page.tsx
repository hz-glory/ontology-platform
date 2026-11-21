import { AccountManager } from "@/components/settings/AccountManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import {
  getAccountProfile,
  getAccountSessions,
  getMfaStatus,
  getOidcIdentities,
  getOidcStatus,
} from "@/lib/settings";
import { usingSessionContext } from "@/lib/session-context";

export const dynamic = "force-dynamic";

export const metadata = { title: "我的账号 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function AccountPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const enforced = usingSessionContext();

  return (
    <SettingsShell tenantSlug={tenantSlug} active="account">
      {enforced ? (
        <AccountManager
          profile={await getAccountProfile()}
          sessions={await getAccountSessions()}
          mfaStatus={await getMfaStatus()}
          oidcIdentities={await getOidcIdentities().catch(() => [])}
          oidcEnabled={(await getOidcStatus().catch(() => ({ enabled: false }))).enabled}
        />
      ) : (
        <p className="rounded-2xl border border-ink/10 bg-white px-4 py-6 text-sm leading-6 text-ink/60 shadow-sm">
          账号资料与会话管理需要真实登录（AUTH_MODE=jwt）。当前开发模式没有登录用户，
          资料与会话接口不接受开发 principal。
        </p>
      )}
    </SettingsShell>
  );
}
