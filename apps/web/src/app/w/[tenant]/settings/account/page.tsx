import type { ReactNode } from "react";

import { ApprovalDelegationManager } from "@/components/settings/ApprovalDelegationManager";
import { AccountManager } from "@/components/settings/AccountManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import {
  getAccountProfile,
  getAccountSessions,
  getApprovalDelegations,
  getMembers,
  getMfaStatus,
  getOidcIdentities,
  getOidcStatus,
  getSettingsTenant,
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

  let account: ReactNode;
  if (enforced) {
    const tenant = await getSettingsTenant(tenantSlug);
    const [profile, sessions, mfaStatus, oidcIdentities, oidcStatus, delegations, members] =
      await Promise.all([
        getAccountProfile(),
        getAccountSessions(),
        getMfaStatus(),
        getOidcIdentities().catch(() => []),
        getOidcStatus().catch(() => ({ enabled: false })),
        getApprovalDelegations(tenant.id).catch(() => []),
        getMembers(tenant.id).catch(() => []),
      ]);
    account = (
      <>
        <AccountManager
          profile={profile}
          sessions={sessions}
          mfaStatus={mfaStatus}
          oidcIdentities={oidcIdentities}
          oidcEnabled={oidcStatus.enabled}
        />
        <ApprovalDelegationManager
          tenantId={tenant.id}
          currentUserId={profile.id}
          delegations={delegations}
          members={members}
        />
      </>
    );
  } else {
    account = (
      <p className="rounded-2xl border border-ink/10 bg-white px-4 py-6 text-sm leading-6 text-ink/60 shadow-sm">
        账号资料、会话与审批委托需要真实登录（AUTH_MODE=jwt）。当前开发模式没有登录用户，
        相关接口不接受开发 principal。
      </p>
    );
  }

  return (
    <SettingsShell tenantSlug={tenantSlug} active="account">
      {account}
    </SettingsShell>
  );
}
