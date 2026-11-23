import { SettingsShell } from "@/components/settings/SettingsShell";
import { SyncFailurePanel } from "@/components/settings/SyncFailurePanel";
import { getProjects, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "同步健康 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function SyncHealthPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const projects = await getProjects(tenant.id);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="sync">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          同步健康视图汇总全部项目的数据同步失败记录，展示失败映射、数据源连接、错误摘要与行级错误数，并可发起一次关联到原运行的新同步。
        </p>
        <SyncFailurePanel
          tenantId={tenant.id}
          tenantSlug={tenant.slug}
          projects={projects}
        />
      </div>
    </SettingsShell>
  );
}
