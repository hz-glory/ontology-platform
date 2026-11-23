import { OutboxDlqPanel } from "@/components/settings/OutboxDlqPanel";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { getProjects, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "集成健康 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function OutboxPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const projects = await getProjects(tenant.id);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="outbox">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          集成健康视图汇总全部项目的外发事件与投递结果。失败事件按退避策略重试，耗尽后进入死信；可在此按项目、状态或主题筛选并重放，重放会写租户审计。
        </p>
        <OutboxDlqPanel tenantId={tenant.id} projects={projects} />
      </div>
    </SettingsShell>
  );
}
