import Link from "next/link";

import { Badge, MetricCard, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { TemplateBootstrap } from "@/components/ontology/TemplateBootstrap";
import { formatChangeSummary, formatDateTime } from "@/lib/format";
import {
  controlTowerPath,
  findVersion,
  getDevContext,
  getVersions,
  loadPublishedActionTypes,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
  orderListPath,
  qualityPath,
  supplyRiskPath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type OntologyPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyOverviewPage({ params }: OntologyPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const versions = await getVersions(context.project.id);
  const published = findVersion(versions, "published");
  const draft = findVersion(versions, "draft");
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const towerPath = controlTowerPath(context.tenant.slug, context.project.slug);
  const ordersPath = orderListPath(context.tenant.slug, context.project.slug);
  const qualityHref = qualityPath(context.tenant.slug, context.project.slug);
  const supplyRiskHref = supplyRiskPath(
    context.tenant.slug,
    context.project.slug,
  );

  const [objectTypes, linkTypes, actionTypes] = published
    ? await Promise.all([
        loadPublishedObjectTypes(context.project.id),
        loadPublishedLinkTypes(context.project.id),
        loadPublishedActionTypes(context.project.id),
      ])
    : [[], [], []];

  const objectCount = published ? objectTypes.length : null;
  const linkCount = published ? linkTypes.length : null;
  const actionCount = published ? actionTypes.length : null;

  const quickLinks = [
    {
      href: `${basePath}/data`,
      title: "对象数据",
      count: objectCount,
      description: "浏览对象实例，搜索、筛选、排序并手工新建。",
    },
    {
      href: `${basePath}/objects`,
      title: "对象类型",
      count: objectCount,
      description: "查看对象主键、标题键、属性和数据约束。",
    },
    {
      href: `${basePath}/links`,
      title: "关系类型",
      count: linkCount,
      description: "查看 from / to、基数和外键或 join 映射。",
    },
    {
      href: `${basePath}/actions`,
      title: "动作类型",
      count: actionCount,
      description: "查看参数、提交条件、规则、副作用和治理。",
    },
    {
      href: `${basePath}/versions`,
      title: "版本历史",
      count: versions.length,
      description: "查看 published、draft 和 revision 记录。",
    },
  ];

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Ontology overview"
        title="本体概览"
        description="查看当前项目的已发布本体结构。对象、关系、动作索引来自最新 published 版本；共享属性、接口与结构修改在表单设计器中编辑 draft。"
        actions={
          <>
            <Badge tone="accent">published indexes</Badge>
            <Link
              href={towerPath}
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white hover:bg-ink/90"
            >
              运营控制塔 →
            </Link>
            <Link
              href={ordersPath}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              订单 360 →
            </Link>
            <Link
              href={qualityHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              质量调查 →
            </Link>
            <Link
              href={supplyRiskHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              供应链风险 →
            </Link>
            <Link
              href={`${basePath}/map`}
              className="rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white"
            >
              本体图谱 →
            </Link>
            <Link
              href={`${basePath}/designer`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              表单设计
            </Link>
            <Link
              href={`${basePath}/editor`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              YAML 编辑
            </Link>
            <a
              href={`/api/v1/projects/${context.project.id}/sdk/package?language=typescript`}
              className="rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-xs font-semibold text-accent hover:bg-accent/10"
            >
              TS SDK ↓
            </a>
            <a
              href={`/api/v1/projects/${context.project.id}/sdk/package?language=python`}
              className="rounded-lg border border-accent/30 bg-accent/5 px-3 py-2 text-xs font-semibold text-accent hover:bg-accent/10"
            >
              Python SDK ↓
            </a>
          </>
        }
      />

      <Link
        href={`${basePath}/map`}
        className="group relative block overflow-hidden rounded-3xl bg-ink px-6 py-7 text-white shadow-sm transition hover:shadow-lg md:px-8 md:py-8"
      >
        <div
          aria-hidden
          className="absolute inset-0 opacity-60"
          style={{
            backgroundImage:
              "radial-gradient(circle at 82% 18%, rgba(15,118,110,0.55), transparent 36%), radial-gradient(circle at 96% 85%, rgba(37,99,235,0.3), transparent 30%)",
          }}
        />
        <div className="relative flex flex-col gap-7 md:flex-row md:items-center md:justify-between">
          <div className="max-w-2xl">
            <p className="text-xs font-semibold uppercase tracking-[0.22em] text-teal-300">
              Visual ontology · read-only
            </p>
            <h3 className="mt-3 text-2xl font-semibold tracking-tight md:text-3xl">
              用一张图读懂业务本体
            </h3>
            <p className="mt-3 max-w-xl text-sm leading-6 text-white/60">
              对象变成节点，关系变成连线。查看业务说明、属性、相邻对象和关联动作，不必先理解 YAML 或 API 结构。
            </p>
            <span className="mt-5 inline-flex items-center gap-2 rounded-full border border-white/15 bg-white/10 px-4 py-2 text-sm font-semibold text-white transition group-hover:border-teal-300/60 group-hover:bg-teal-300/10">
              打开本体图谱
              <span aria-hidden>→</span>
            </span>
          </div>
          <svg
            aria-hidden
            viewBox="0 0 360 190"
            className="hidden h-44 w-80 shrink-0 md:block"
          >
            <g stroke="rgba(255,255,255,0.28)" strokeWidth="1.5" fill="none">
              <path d="M 96 76 L 214 48" />
              <path d="M 96 76 L 216 126" />
              <path d="M 214 48 L 302 88" />
              <path d="M 216 126 L 302 88" />
              <path d="M 214 48 L 216 126" strokeDasharray="5 4" />
            </g>
            <g>
              <rect x="38" y="52" width="104" height="46" rx="13" fill="rgba(255,255,255,0.1)" stroke="rgba(255,255,255,0.22)" />
              <circle cx="57" cy="75" r="8" fill="rgba(45,212,191,0.28)" />
              <text x="72" y="72" fill="white" fontSize="12" fontWeight="600">Order</text>
              <text x="72" y="86" fill="rgba(255,255,255,0.45)" fontSize="9">7 个属性</text>

              <rect x="174" y="24" width="98" height="42" rx="12" fill="rgba(255,255,255,0.1)" stroke="rgba(255,255,255,0.22)" />
              <circle cx="191" cy="45" r="7" fill="rgba(96,165,250,0.3)" />
              <text x="204" y="49" fill="white" fontSize="11" fontWeight="600">Refund</text>

              <rect x="176" y="104" width="98" height="42" rx="12" fill="rgba(255,255,255,0.1)" stroke="rgba(255,255,255,0.22)" />
              <circle cx="193" cy="125" r="7" fill="rgba(192,132,252,0.3)" />
              <text x="206" y="129" fill="white" fontSize="11" fontWeight="600">Shipment</text>

              <rect x="264" y="66" width="94" height="42" rx="12" fill="rgba(255,255,255,0.1)" stroke="rgba(255,255,255,0.22)" />
              <circle cx="281" cy="87" r="7" fill="rgba(251,146,60,0.3)" />
              <text x="294" y="91" fill="white" fontSize="11" fontWeight="600">Supplier</text>
            </g>
            <text x="38" y="174" fill="rgba(255,255,255,0.35)" fontSize="9">
              点击节点查看业务详情 · 点击连线查看关系
            </text>
          </svg>
        </div>
      </Link>

      {!published ? (
        <Panel className="border-amber-200 bg-amber-50/70">
          <p className="text-sm font-semibold text-amber-900">当前项目还没有已发布本体</p>
          <p className="mt-2 text-sm leading-6 text-amber-900/70">
            选择一个起始模板，一键安装到草稿并发布 v1；也可以在本体编辑器中自行建模后发布。
          </p>
          <div className="mt-4">
            <TemplateBootstrap projectId={context.project.id} />
          </div>
        </Panel>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <MetricCard
          label="已发布版本"
          value={published ? `v${published.version}` : "—"}
          detail={
            published
              ? `revision ${published.revision} · ${formatDateTime(published.publishedAt, timezone)}`
              : "尚无 published 版本"
          }
          tone={published ? "success" : "warning"}
        />
        <MetricCard
          label="当前草稿"
          value={draft ? `v${draft.version}` : "—"}
          detail={draft ? `revision ${draft.revision}` : "没有待发布草稿"}
          tone={draft ? "warning" : "neutral"}
        />
        <MetricCard
          label="对象类型"
          value={objectCount ?? "—"}
          detail="最新 published 索引"
          tone={objectCount ? "accent" : "neutral"}
        />
        <MetricCard
          label="关系类型"
          value={linkCount ?? "—"}
          detail="from / to、基数、join"
          tone={linkCount ? "accent" : "neutral"}
        />
        <MetricCard
          label="动作类型"
          value={actionCount ?? "—"}
          detail="参数、规则、治理"
          tone={actionCount ? "accent" : "neutral"}
        />
      </section>

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
        {quickLinks.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="group rounded-2xl border border-ink/10 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-accent/30 hover:shadow-md"
          >
            <div className="flex items-start justify-between gap-3">
              <p className="text-sm font-semibold">{item.title}</p>
              <span className="text-2xl font-semibold tracking-tight text-ink/25 transition group-hover:text-accent">
                {item.count ?? "—"}
              </span>
            </div>
            <p className="mt-3 text-xs leading-5 text-ink/50">{item.description}</p>
            <p className="mt-4 text-xs font-medium text-accent">查看 →</p>
          </Link>
        ))}
      </section>

      <section className="grid gap-6 lg:grid-cols-[1.25fr_0.75fr]">
        <Panel>
          <div className="flex items-center justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold">最近版本</h3>
              <p className="mt-1 text-xs text-ink/45">最多显示 5 条；完整记录在版本页。</p>
            </div>
            <Link href={`${basePath}/versions`} className="text-xs font-semibold text-accent">
              全部版本 →
            </Link>
          </div>

          {versions.length === 0 ? (
            <p className="mt-5 text-sm text-ink/50">还没有 ontology 版本。</p>
          ) : (
            <ol className="mt-5 divide-y divide-ink/5">
              {versions.slice(0, 5).map((version) => (
                <li key={version.id} className="flex flex-col gap-2 py-3 md:flex-row md:items-center">
                  <div className="flex w-28 shrink-0 items-center gap-2">
                    <span className="text-sm font-semibold">v{version.version}</span>
                    <StatusBadge status={version.status} />
                  </div>
                  <p className="w-24 shrink-0 text-xs text-ink/45">rev {version.revision}</p>
                  <p className="min-w-0 flex-1 text-xs text-ink/55">
                    {formatChangeSummary(version.changeSummary)}
                  </p>
                  <p className="shrink-0 text-xs text-ink/35">
                    {formatDateTime(version.publishedAt ?? version.createdAt, timezone)}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </Panel>

        <div className="rounded-2xl border border-ink/10 bg-ink p-6 text-white shadow-sm">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-white/45">
            Scope
          </p>
          <h3 className="mt-3 text-xl font-semibold">索引只读，草稿可写</h3>
          <p className="mt-3 text-sm leading-6 text-white/60">
            对象、关系、动作和版本读取已发布数据；表单设计器覆盖对象、关系、动作、共享属性和接口，
            支持保存、发布、重载和 revision 冲突恢复。YAML 编辑器继续维护复杂字段。
          </p>
          <div className="mt-5 flex flex-wrap gap-2">
            <span className="rounded-full border border-white/15 px-3 py-1 text-xs text-white/70">
              可视化图谱
            </span>
            <span className="rounded-full border border-white/15 px-3 py-1 text-xs text-white/70">
              发布即版本
            </span>
          </div>
        </div>
      </section>
    </div>
  );
}