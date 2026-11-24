import Link from "next/link";

import { Panel } from "@/components/ontology/ui";
import { SettingsShell } from "@/components/settings/SettingsShell";
import { TenantForm } from "@/components/settings/TenantForm";
import { fetchApiReadiness } from "@/lib/api";
import { getRuntimeInfo } from "@/lib/runtime";
import { canManage, getSettingsTenant } from "@/lib/settings";

export const dynamic = "force-dynamic";

export const metadata = { title: "租户设置 · ODP Core" };

type PageProps = {
  params: Promise<{ tenant: string }>;
};

const ENVIRONMENT_LABELS: Record<string, string> = {
  development: "开发",
  test: "测试",
  production: "生产",
};

export default async function TenantSettingsPage({ params }: PageProps) {
  const { tenant: tenantSlug } = await params;
  const tenant = await getSettingsTenant(tenantSlug);
  const [runtime, readiness] = await Promise.all([getRuntimeInfo(), fetchApiReadiness()]);
  const environment = ENVIRONMENT_LABELS[runtime.environment] ?? runtime.environment;
  const databaseOk = readiness.checks?.database === "ok";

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

        <Panel>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.18em] text-ink/40">
                Runtime
              </p>
              <h2 className="mt-1 text-lg font-semibold">环境与版本</h2>
              <p className="mt-1 text-xs leading-5 text-ink/50">
                这里展示 API 实际报告的部署环境与版本，以及当前 Web 进程的认证状态。
              </p>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${
                runtime.authEnforced
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                  : "border-amber-200 bg-amber-50 text-amber-800"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  runtime.authEnforced ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              {runtime.authEnforced ? "已登录会话" : "开发模式"}
            </span>
          </div>

          <dl className="mt-4 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-ink/10 px-3 py-2.5">
              <dt className="text-ink/45">部署环境</dt>
              <dd className="mt-1 font-semibold text-ink">
                {environment}
                <span className="ml-1 font-mono text-[0.68rem] font-normal text-ink/40">
                  {runtime.environment}
                </span>
              </dd>
            </div>
            <div className="rounded-xl border border-ink/10 px-3 py-2.5">
              <dt className="text-ink/45">API 版本</dt>
              <dd className="mt-1 font-semibold text-ink">
                {runtime.version === "unknown" ? "不可用" : `v${runtime.version}`}
              </dd>
            </div>
            <div className="rounded-xl border border-ink/10 px-3 py-2.5">
              <dt className="text-ink/45">认证状态</dt>
              <dd className="mt-1 font-semibold text-ink">
                {runtime.authEnforced ? "会话登录已启用" : "开发上下文（仅本地）"}
              </dd>
            </div>
            <div className="rounded-xl border border-ink/10 px-3 py-2.5">
              <dt className="text-ink/45">Prometheus 指标</dt>
              <dd className="mt-1 font-semibold text-ink">
                <Link href="/api/backend/v1/metrics" target="_blank" className="text-accent hover:underline">
                  /metrics
                </Link>
              </dd>
            </div>
            <div className="rounded-xl border border-ink/10 px-3 py-2.5">
              <dt className="text-ink/45">API / 数据库</dt>
              <dd className="mt-1 flex flex-wrap items-center gap-1.5 font-semibold text-ink">
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[0.68rem] ${
                    runtime.apiStatus === "ok"
                      ? "bg-emerald-50 text-emerald-700"
                      : "bg-amber-50 text-amber-800"
                  }`}
                >
                  API {runtime.apiStatus === "ok" ? "正常" : "异常"}
                </span>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[0.68rem] ${
                    databaseOk ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-800"
                  }`}
                >
                  数据库 {databaseOk ? "正常" : "异常"}
                </span>
              </dd>
            </div>
          </dl>
        </Panel>
      </div>
    </SettingsShell>
  );
}
