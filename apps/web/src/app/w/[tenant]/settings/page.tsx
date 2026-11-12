import { SettingsShell } from "@/components/settings/SettingsShell";
import { TenantForm } from "@/components/settings/TenantForm";
import { canManage, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "租户设置 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function TenantSettingsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="tenant">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          租户是成员、组、项目与审计的顶层边界。名称修改会写入审计并立即生效。
        </p>
        <TenantForm
          tenantId={tenant.id}
          name={tenant.name}
          slug={tenant.slug}
          timezone={tenant.timezone}
          locale={tenant.locale}
          canManage={canManage(tenant.role)}
        />
      </div>
    </SettingsShell>
  );
}
