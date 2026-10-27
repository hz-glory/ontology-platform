import Link from "next/link";

import { Badge, MetricCard, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { formatChangeSummary, formatDateTime } from "@/lib/format";
import {
  findVersion,
  getDevContext,
  getVersions,
  loadPublishedActionTypes,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type OntologyPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function OntologyOverviewPage({ params }: OntologyPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const versions = await getVersions(context.project.id);
  const published = findVersion(versions, "published");
  const draft = findVersion(versions, "draft");
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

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
              href={`${basePath}/designer`}
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
            >
              表单设计 →
            </Link>
            <Link
              href={`${basePath}/editor`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              YAML 编辑
            </Link>
          </>
        }
      />

      {!published ? (
        <Panel className="border-amber-200 bg-amber-50/70">
          <p className="text-sm font-semibold text-amber-900">当前项目还没有已发布本体</p>
          <p className="mt-2 text-sm leading-6 text-amber-900/70">
            运行 <code className="rounded bg-white/70 px-1.5 py-0.5 font-mono">make seed</code>{" "}
            安装 retail 模板并发布 v1，或通过 API 安装模板后发布草稿。
          </p>
        </Panel>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <MetricCard
          label="已发布版本"
          value={published ? `v${published.version}` : "—"}
          detail={
            published
              ? `revision ${published.revision} · ${formatDateTime(published.publishedAt)}`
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

      <section className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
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
                    {formatDateTime(version.publishedAt ?? version.createdAt)}
                  </p>
                </li>
              ))}
            </ol>
          )}
        </Panel>

        <Panel className="bg-ink text-white">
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
              form designer live
            </span>
            <span className="rounded-full border border-white/15 px-3 py-1 text-xs text-white/70">
              T9 complete
            </span>
          </div>
        </Panel>
      </section>
    </div>
  );
}
