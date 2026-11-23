import { WebhookDeliveryLog } from "@/components/settings/WebhookDeliveryLog";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { WebhooksManager } from "@/components/settings/WebhooksManager";
import { getProjects, getSettingsTenant, getWebhooks } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "Webhook · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

export default async function WebhooksPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const [webhooks, projects] = await Promise.all([
    getWebhooks(tenant.id),
    getProjects(tenant.id),
  ]);

  return (
    <SettingsShell tenantSlug={tenantSlug} active="webhooks">
      <div className="flex flex-col gap-4">
        <p className="text-sm leading-6 text-ink/60">
          Webhook 订阅把平台事件（动作执行、对象变更、导入完成等）推送到你的系统：主题过滤、按订阅密钥做
          <span className="font-mono"> HMAC-SHA256 </span>
          签名、失败自动重试。签名密钥只在创建时显示一次，请立即保存到接收端。详见手册 09 章。
        </p>
        <WebhooksManager tenantId={tenant.id} projects={projects} webhooks={webhooks} />
        <WebhookDeliveryLog tenantId={tenant.id} webhooks={webhooks} />
      </div>
    </SettingsShell>
  );
}
