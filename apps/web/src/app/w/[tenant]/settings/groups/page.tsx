import { GroupsManager } from "@/components/settings/GroupsManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { canManage, getGroups, getMembers, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "组 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function GroupsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const [groups, members] = await Promise.all([getGroups(tenant.id), getMembers(tenant.id)]);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="groups">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          组与角色取并集决定动作权限（requiredGroups）与审批人。组名租户内唯一；删除组时清理成员关系，动作审批快照保留历史。
        </p>
        <GroupsManager
          tenantId={tenant.id}
          canManage={canManage(tenant.role)}
          groups={groups}
          members={members}
        />
      </div>
    </SettingsShell>
  );
}
