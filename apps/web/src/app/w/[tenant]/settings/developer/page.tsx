import { SettingsShell } from "@/components/settings/SettingsShell";
import { DeveloperConsole } from "@/components/settings/DeveloperConsole";
import { apiPublicBaseUrl } from "@/lib/api";
import {
  canManage,
  getApiKeys,
  getProjects,
  getSettingsTenant,
  type ApiKey,
} from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "开发者 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function DeveloperSettingsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const manager = canManage(tenant.role);
  const [projects, apiKeys] = await Promise.all([
    getProjects(tenant.id),
    manager
      ? getApiKeys(tenant.id).catch((): ApiKey[] => [])
      : Promise.resolve<ApiKey[]>([]),
  ]);

  const apiBase = apiPublicBaseUrl();
  const mcpUrl = process.env.NEXT_PUBLIC_MCP_URL ?? "http://localhost:8001/mcp";
  const llmsUrl = `${mcpUrl.replace(/\/mcp\/?$/, "")}/llms.txt`;

  return (
    <SettingsShell tenantSlug={tenantSlug} active="developer">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          面向集成开发者的自助入口：创建租户 API Key、复制 MCP / REST 配置、导出 OpenAPI
          与本体 schema，并在测试台直接调用 MCP 工具。密钥只存哈希，明文仅显示一次；撤销即时生效。详见手册
          09 章。
        </p>
        <DeveloperConsole
          tenantId={tenant.id}
          apiBase={apiBase}
          mcpUrl={mcpUrl}
          llmsUrl={llmsUrl}
          docsUrl={`${apiBase}/docs`}
          openapiUrl={`${apiBase}/openapi.json`}
          projects={projects}
          apiKeys={apiKeys}
          canManage={manager}
        />
      </div>
    </SettingsShell>
  );
}
