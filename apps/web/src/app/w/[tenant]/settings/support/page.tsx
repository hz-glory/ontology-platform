import { SupportGrantsManager } from "@/components/settings/SupportGrantsManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { canManage, getProjects, getSettingsTenant, getSupportGrants } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "支持授权 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function SupportGrantsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const [grants, projects] = await Promise.all([
    getSupportGrants(tenant.id),
    getProjects(tenant.id),
  ]);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="support">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          支持授权（Support Grant）为外部实施工程师提供限时、限权的项目访问：身份为
          <span className="font-mono"> fde_support</span>，操作带
          <span className="font-mono"> grantId </span>
          写入审计；不能发布本体、创建对象、邀请成员或创建 API Key。撤销即时生效。
        </p>
        <SupportGrantsManager
          tenantId={tenant.id}
          projects={projects}
          grants={grants}
        />
      </div>
    </SettingsShell>
  );
}
