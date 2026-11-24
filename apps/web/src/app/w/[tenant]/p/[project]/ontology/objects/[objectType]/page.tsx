import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, InlineCode, PageHeader, Panel, StatusBadge } from "@/components/ontology/ui";
import { formatDataType } from "@/lib/format";
import {
  getDevContext,
  loadPublishedActionTypes,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ObjectTypePageProps = {
  params: Promise<{ tenant: string; project: string; objectType: string }>;
};

export default async function ObjectTypeDetailPage({ params }: ObjectTypePageProps) {
  const { tenant, project, objectType: apiName } = await params;
  const context = await getDevContext(tenant, project);
  const [objectTypes, actionTypes, linkTypes] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    loadPublishedActionTypes(context.project.id),
    loadPublishedLinkTypes(context.project.id),
  ]);
  const objectType = objectTypes.find((candidate) => candidate.apiName === apiName);
  if (!objectType) notFound();

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const config = objectType.config;
  const properties = config.properties ?? [];
  const actions = actionTypes.filter(
    (action) =>
      action.targetObjectType === apiName ||
      (action.config.parameters ?? []).some(
        (parameter) => parameter.dataType?.type === "objectRef" && parameter.dataType.objectType === apiName,
      ),
  );
  const links = linkTypes.filter(
    (link) => link.fromType === apiName || link.toType === apiName,
  );
  const exportBase = `/api/backend/v1/projects/${context.project.id}/ontology/export`;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Published schema · object type"
        title={config.displayName ?? apiName}
        description={config.description ?? "暂无描述"}
        actions={
          <>
            <StatusBadge status={config.status} />
            <InlineCode>{apiName}</InlineCode>
            <Link
              href={`${basePath}/data/${encodeURIComponent(apiName)}`}
              className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
            >
              浏览对象
            </Link>
          </>
        }
      />

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Panel>
          <p className="text-xs text-ink/45">主键</p>
          <p className="mt-1 font-mono text-sm">{objectType.primaryKey}</p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">标题键</p>
          <p className="mt-1 font-mono text-sm">{objectType.titleKey}</p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">属性数量</p>
          <p className="mt-1 text-sm font-semibold">{properties.length}</p>
        </Panel>
        <Panel>
          <p className="text-xs text-ink/45">Schema 导出</p>
          <div className="mt-1 flex gap-3 text-xs font-semibold text-accent">
            <a href={`${exportBase}?format=yaml`}>YAML</a>
            <a href={`${exportBase}?format=json`}>JSON</a>
          </div>
        </Panel>
      </section>

      <Panel>
        <h2 className="text-base font-semibold">属性</h2>
        {properties.length === 0 ? (
          <p className="mt-3 text-sm text-ink/50">这个对象类型还没有属性。</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-sm">
              <thead className="border-b border-ink/10 text-xs uppercase tracking-[0.14em] text-ink/40">
                <tr>
                  <th className="pb-3 pr-4 font-medium">属性</th>
                  <th className="pb-3 pr-4 font-medium">类型</th>
                  <th className="pb-3 pr-4 font-medium">约束</th>
                  <th className="pb-3 font-medium">说明</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink/5">
                {properties.map((property) => (
                  <tr key={property.apiName} className="align-top">
                    <td className="py-3 pr-4">
                      <div className="font-medium">{property.displayName ?? property.apiName}</div>
                      <InlineCode>{property.apiName}</InlineCode>
                    </td>
                    <td className="py-3 pr-4 text-ink/65">{formatDataType(property.dataType)}</td>
                    <td className="py-3 pr-4">
                      <div className="flex flex-wrap gap-1.5">
                        {property.required ? <Badge tone="accent">必填</Badge> : null}
                        {property.unique ? <Badge>唯一</Badge> : null}
                        {property.sensitive ? <Badge tone="warning">敏感</Badge> : null}
                      </div>
                    </td>
                    <td className="py-3 text-ink/55">{property.description ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <div className="grid gap-6 lg:grid-cols-2">
        <Panel>
          <h2 className="text-base font-semibold">引用它的动作</h2>
          {actions.length === 0 ? (
            <p className="mt-3 text-sm text-ink/50">没有动作引用该对象类型。</p>
          ) : (
            <ul className="mt-3 divide-y divide-ink/5 text-sm">
              {actions.map((action) => (
                <li key={action.apiName} className="py-2">
                  <Link
                    href={`${basePath}/actions/${encodeURIComponent(action.apiName)}`}
                    className="font-medium hover:text-accent"
                  >
                    {action.config.displayName ?? action.apiName}
                  </Link>
                  <InlineCode>{action.apiName}</InlineCode>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel>
          <h2 className="text-base font-semibold">相关关系</h2>
          {links.length === 0 ? (
            <p className="mt-3 text-sm text-ink/50">没有关系类型连接该对象类型。</p>
          ) : (
            <ul className="mt-3 divide-y divide-ink/5 text-sm">
              {links.map((link) => (
                <li key={link.apiName} className="py-2">
                  <Link
                    href={`${basePath}/links`}
                    className="font-medium hover:text-accent"
                  >
                    {link.config.displayName ?? link.apiName}
                  </Link>
                  <span className="ml-2 text-xs text-ink/45">
                    {link.fromType} → {link.toType}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Link href={`${basePath}/objects`} className="text-xs font-semibold text-accent">
        ← 返回对象类型目录
      </Link>
    </div>
  );
}
