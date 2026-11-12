import { MembersManager } from "@/components/settings/MembersManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { canManage, getMembers, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "成员 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function MembersPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const members = await getMembers(tenant.id);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="members">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          角色变更立即生效并写审计；移除成员会撤销其在本租户的全部会话。至少保留一个
          owner，且 owner 不能移除自己。
        </p>
        <MembersManager
          tenantId={tenant.id}
          role={tenant.role}
          canManage={canManage(tenant.role)}
          members={members}
        />
      </div>
    </SettingsShell>
  );
}
