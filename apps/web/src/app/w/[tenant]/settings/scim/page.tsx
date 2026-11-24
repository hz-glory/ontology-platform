import { SamlConfigManager } from "@/components/settings/SamlConfigManager";
import { ScimTokenManager } from "@/components/settings/ScimTokenManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { getScimTokens, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "企业身份 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function ScimPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const tokens = await getScimTokens(tenant.id);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="scim">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          企业身份目录可通过 SCIM 2.0 自动供给租户成员。创建租户级 Bearer 令牌后，在 IdP 中配置
          <span className="font-mono"> https://&lt;host&gt;/scim/v2 </span>
          ；用户的角色映射为 tenant role（viewer / operator / builder / admin / owner），停用用户会即时撤销成员资格。
        </p>
        <ScimTokenManager tenantId={tenant.id} tokens={tokens} />
        <SamlConfigManager tenantId={tenant.id} />
      </div>
    </SettingsShell>
  );
}
