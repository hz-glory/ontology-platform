import { ProjectsManager } from "@/components/settings/ProjectsManager";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { canManage, getProjects, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "项目 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function ProjectsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const projects = await getProjects(tenant.id);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="projects">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          项目是 schema、数据、动作与审计的隔离单元（每租户默认最多 10 个）。归档为软删除：归档后只读，仍可查看。
        </p>
        <ProjectsManager
          tenantId={tenant.id}
          canManage={canManage(tenant.role)}
          isOwner={tenant.role === "owner" || tenant.role === "admin"}
          projects={projects}
        />
      </div>
    </SettingsShell>
  );
}
