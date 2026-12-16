import Link from "next/link";
import { notFound } from "next/navigation";

import { ActionLauncher } from "@/components/ontology/actions/ActionLauncher";
import { ArchiveObjectButton } from "@/components/ontology/data/ArchiveObjectButton";
import { ObjectAttachmentsPanel } from "@/components/ontology/data/ObjectAttachmentsPanel";
import { ObjectCommentsPanel } from "@/components/ontology/data/ObjectCommentsPanel";
import { ObjectHistoryPanel } from "@/components/ontology/data/ObjectHistoryPanel";
import { Badge, PageHeader, Panel } from "@/components/ontology/ui";
import {
  fetchObjectAudit,
  fetchObjectEntry,
  fetchObjectLinks,
  isApiError,
} from "@/lib/api";
import type { LinkTypeIndex, ObjectLinkListResponse } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import {
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedActionTypes,
  loadPublishedLinkTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import {
  auditChangeSummary,
  canWriteObjectType,
  formatObjectValue,
  groupObjectFields,
  objectFields,
  objectTypeLabel,
  riskTier,
} from "@/lib/object-data";

export const dynamic = "force-dynamic";

type ObjectDetailPageProps = {
  params: Promise<{
    tenant: string;
    project: string;
    objectType: string;
    primaryKey: string;
  }>;
};

type GroupSpec = {
  key: string;
  link: LinkTypeIndex;
  direction: "outgoing" | "incoming";
};

type LinkGroup = GroupSpec & { page: ObjectLinkListResponse };

export default async function ObjectDetailPage({ params }: ObjectDetailPageProps) {
  const { tenant, project, objectType: objectTypeName, primaryKey } = await params;
  const context = await getDevContext(tenant, project);
  const timezone = context.tenant.timezone || "UTC";
  const [objectTypes, sharedTypes, linkTypes, actionTypes] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    getPublishedSharedPropertyTypes(context.project.id),
    loadPublishedLinkTypes(context.project.id),
    loadPublishedActionTypes(context.project.id),
  ]);
  const objectType = objectTypes.find((candidate) => candidate.apiName === objectTypeName);
  if (!objectType) {
    notFound();
  }

  let object;
  try {
    object = await fetchObjectEntry(context.project.id, objectType.apiName, primaryKey);
  } catch (error) {
    if (isApiError(error, "OBJECT_NOT_FOUND")) {
      notFound();
    }
    throw error;
  }

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const listHref = `${basePath}/data/${encodeURIComponent(objectType.apiName)}`;
  const detailHref = `${listHref}/${encodeURIComponent(object.primaryKey)}`;
  const canWrite = canWriteObjectType(objectType);

  const groupSpecs: GroupSpec[] = [];
  for (const link of linkTypes) {
    const outgoing = link.fromType === objectType.apiName;
    const incoming = link.toType === objectType.apiName;
    if (outgoing) {
      groupSpecs.push({ key: `${link.apiName}:outgoing`, link, direction: "outgoing" });
    }
    if (incoming) {
      groupSpecs.push({ key: `${link.apiName}:incoming`, link, direction: "incoming" });
    }
  }

  const [audit, linkGroups] = await Promise.all([
    fetchObjectAudit(context.project.id, objectType.apiName, object.primaryKey, 50),
    Promise.all(
      groupSpecs.map(async (spec) => ({
        ...spec,
        page: await fetchObjectLinks(
          context.project.id,
          objectType.apiName,
          object.primaryKey,
          spec.link.apiName,
          { limit: 5, direction: spec.direction },
        ),
      })),
    ),
  ]);

  const fields = objectFields(objectType, sharedTypes);
  const propertyGroups = groupObjectFields(fields);
  const availableActions = actionTypes.filter(
    (action) => action.targetObjectType === objectType.apiName,
  );
  // D6: inline edit only exposes FDE-declared modifyObject actions whose
  // assignment references a sibling value parameter.
  const inlineEdits = actionTypes.flatMap((action) => {
    const rules = (action.config?.rules ?? []) as Array<{
      type?: string;
      object?: string;
      assignments?: Record<string, unknown>;
    }>;
    const rule = rules.find((item) => item.type === "modifyObject");
    if (!rule || !rule.assignments || Object.keys(rule.assignments).length !== 1) return [];
    const property = Object.keys(rule.assignments)[0];
    const expression = rule.assignments[property];
    if (typeof expression !== "string" || !expression.startsWith("$")) return [];
    const valueParam = expression.slice(1);
    const params = action.config?.parameters ?? [];
    if (!params.some((param) => param.name === valueParam)) return [];
    if (!params.some((param) => param.dataType?.type === "objectRef" && param.dataType?.objectType === objectType.apiName)) {
      return [];
    }
    const field = fields.find((candidate) => candidate.apiName === property);
    return [
      {
        action: action.apiName,
        property,
        label: field?.label ?? property,
        value: String(object.data[property] ?? ""),
      },
    ];
  });
  const outgoingGroups = linkGroups.filter((group) => group.direction === "outgoing");
  const incomingGroups = linkGroups.filter((group) => group.direction === "incoming");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Object detail"
        title={object.title}
        description={`${objectTypeLabel(objectType)} · ${object.primaryKey}`}
        actions={
          <>
            <Badge tone="accent">revision {object.revision}</Badge>
            {object.maskedFields && object.maskedFields.length > 0 ? (
              <Badge tone="warning">{object.maskedFields.length} 个敏感字段已隐藏</Badge>
            ) : null}
            <Badge tone={["high", "critical"].includes(riskTier(objectType)) ? "warning" : "neutral"}>
              risk {riskTier(objectType)}
            </Badge>
            <Link
              href={listHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              返回列表
            </Link>
            {canWrite ? (
              <>
                <Link
                  href={`${detailHref}/edit`}
                  className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
                >
                  编辑对象
                </Link>
                <ArchiveObjectButton
                  tenant={context.tenant.slug}
                  project={context.project.slug}
                  basePath={basePath}
                  objectType={objectType.apiName}
                  primaryKey={object.primaryKey}
                  revision={object.revision}
                  objectLabel={objectTypeLabel(objectType)}
                />
              </>
            ) : null}
          </>
        }
      />

      {!canWrite ? (
        <Panel className="border-amber-200 bg-amber-50/70">
          <p className="text-sm font-semibold text-amber-900">
            high / critical 对象已隐藏 Web 写入口
          </p>
          <p className="mt-2 text-sm leading-6 text-amber-900/70">
            当前对象风险层级为 {riskTier(objectType)}。请通过业务动作或受控 REST
            流程修改数据；Web 只提供只读浏览。
          </p>
        </Panel>
      ) : null}

      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <MetaCard label="主键" value={object.primaryKey} mono />
        <MetaCard label="对象 ID" value={object.id} mono />
        <MetaCard label="创建时间" value={formatDateTime(object.createdAt, timezone)} />
        <MetaCard label="更新时间" value={formatDateTime(object.updatedAt, timezone)} />
      </section>

      <div className="grid gap-6 xl:grid-cols-[1.35fr_0.85fr]">
        <div className="space-y-6">
          {propertyGroups.map((group) => (
            <Panel key={group.key}>
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-base font-semibold">{group.label}</h3>
                <Badge>{group.fields.length} 个属性</Badge>
              </div>
              <dl className="mt-4 grid gap-4 md:grid-cols-2">
                {group.fields.map((field) => (
                  <div key={field.apiName} className="rounded-xl border border-ink/5 bg-paper/50 p-3">
                    <dt className="flex flex-wrap items-center gap-1.5 text-xs font-semibold text-ink/55">
                      {field.label}
                      <span className="font-mono text-[10px] font-normal text-ink/30">
                        {field.apiName}
                      </span>
                      {field.sensitive ? <Badge tone="warning">敏感</Badge> : null}
                      {object.maskedFields?.includes(field.apiName) ? (
                        <Badge tone="danger">已隐藏</Badge>
                      ) : null}
                      {field.derived ? <Badge tone="accent">派生</Badge> : null}
                      {displayTone(object.displayValues?.[field.apiName]?.tone) ? (
                        <Badge tone={displayTone(object.displayValues?.[field.apiName]?.tone)}>
                          {displayToneLabel(object.displayValues?.[field.apiName]?.tone)}
                        </Badge>
                      ) : null}
                    </dt>
                    <dd className="mt-1.5 break-words text-sm text-ink/80">
                      {object.displayValues?.[field.apiName]?.text ??
                        formatObjectValue(object.data[field.apiName])}
                    </dd>
                  </div>
                ))}
              </dl>
            </Panel>
          ))}

          <RelationshipSection
            title="出边关系"
            description="当前对象指向其他对象的关系，按 Link Type 分组。"
            groups={outgoingGroups}
            basePath={basePath}
            empty="当前对象没有出边关系。"
          />
          <RelationshipSection
            title="入边关系"
            description="其他对象指向当前对象的关系，按 Link Type 分组。"
            groups={incomingGroups}
            basePath={basePath}
            empty="当前对象没有入边关系。"
          />
        </div>

        <div className="space-y-6">
          <Panel>
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold">可用动作</h3>
                <p className="mt-1 text-xs text-ink/45">
                  目标为 {objectTypeLabel(objectType)} 的动作类型。
                </p>
              </div>
              <Badge>{availableActions.length}</Badge>
            </div>
            {availableActions.length === 0 ? (
              <p className="mt-4 text-sm leading-6 text-ink/45">
                当前没有以该对象类型为目标动作的动作类型。
              </p>
            ) : (
              <div className="mt-4 space-y-2">
                {availableActions.map((action) => (
                  <ActionLauncher
                    key={action.apiName}
                    tenant={context.tenant.slug}
                    project={context.project.slug}
                    basePath={basePath}
                    action={action}
                    target={{
                      id: object.id,
                      objectType: object.objectType,
                      primaryKey: object.primaryKey,
                      title: object.title,
                      revision: object.revision,
                    }}
                    sharedTypes={sharedTypes}
                  />
                ))}
              </div>
            )}
            <p className="mt-4 rounded-xl border border-dashed border-ink/10 px-3 py-2 text-xs leading-5 text-ink/40">
              执行前先预览参数与提交条件；需审批的动作会进入审批箱，审批通过后只执行一次。
            </p>
          </Panel>

          <Panel>
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold">评论与行内编辑</h3>
                <p className="mt-1 text-xs text-ink/45">
                  异步留痕可 @同租户成员；字段修改经已发布动作执行。
                </p>
              </div>
            </div>
            <div className="mt-4">
              <ObjectCommentsPanel
                projectId={context.project.id}
                objectType={objectType.apiName}
                primaryKey={object.primaryKey}
                timezone={timezone}
                inlineEdits={inlineEdits}
              />
            </div>
          </Panel>

          <Panel>
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold">历史快照与回放</h3>
                <p className="mt-1 text-xs text-ink/45">
                  按 revision 回放对象当时的值，并与当前态对比。
                </p>
              </div>
            </div>
            <div className="mt-4">
              <ObjectHistoryPanel
                projectId={context.project.id}
                objectType={objectType.apiName}
                primaryKey={object.primaryKey}
                timezone={timezone}
              />
            </div>
          </Panel>

          <Panel>
            <ObjectAttachmentsPanel
              projectId={context.project.id}
              objectType={objectType.apiName}
              primaryKey={object.primaryKey}
              timezone={timezone}
            />
          </Panel>

          <Panel>
            <div className="flex items-center justify-between gap-3">
              <div>
                <h3 className="text-base font-semibold">审计时间线</h3>
                <p className="mt-1 text-xs text-ink/45">最近 50 条对象审计事件。</p>
              </div>
              <Badge>{audit.events.length}</Badge>
            </div>
            {audit.events.length === 0 ? (
              <p className="mt-4 text-sm text-ink/45">暂无审计事件。</p>
            ) : (
              <ol className="mt-4 space-y-3">
                {audit.events.map((event) => (
                  <li
                    key={event.id}
                    className="rounded-xl border border-ink/5 bg-paper/50 px-3 py-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="accent">{event.eventType}</Badge>
                      <span className="text-xs text-ink/40">{event.actorType}</span>
                      <span className="ml-auto text-xs text-ink/35">
                        {formatDateTime(event.createdAt, timezone)}
                      </span>
                    </div>
                    <p className="mt-2 text-xs leading-5 text-ink/55">
                      {auditChangeSummary(event.before, event.after)}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </Panel>

          <Panel className="bg-ink text-white">
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-white/45">
              Write path
            </p>
            <h3 className="mt-2 text-base font-semibold">编辑走系统数据录入动作</h3>
            <p className="mt-2 text-xs leading-5 text-white/60">
              Web 不提供任意字段裸改。update / archive 继续使用 If-Match revision 和
              Idempotency-Key；并发修改会返回 VERSION_CONFLICT。
            </p>
            <p className="mt-3 font-mono text-[11px] text-white/40">
              system:update:{objectType.apiName}
            </p>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function displayTone(tone?: string): "success" | "warning" | "danger" | "neutral" | undefined {
  if (tone === "success" || tone === "warning" || tone === "danger" || tone === "neutral") {
    return tone;
  }
  return undefined;
}

function displayToneLabel(tone?: string): string | undefined {
  const resolved = displayTone(tone);
  if (!resolved) return undefined;
  return { success: "良好", warning: "警告", danger: "风险", neutral: "提示" }[resolved];
}

function MetaCard({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase tracking-[0.14em] text-ink/40">
        {label}
      </p>
      <p className={`mt-2 break-all text-sm text-ink/75 ${mono ? "font-mono text-xs" : ""}`}>
        {value}
      </p>
    </div>
  );
}

function RelationshipSection({
  title,
  description,
  groups,
  basePath,
  empty,
}: {
  title: string;
  description: string;
  groups: LinkGroup[];
  basePath: string;
  empty: string;
}) {
  return (
    <Panel>
      <div className="flex items-center justify-between gap-3">
        <div>
          <h3 className="text-base font-semibold">{title}</h3>
          <p className="mt-1 text-xs text-ink/45">{description}</p>
        </div>
        <Badge>{groups.reduce((total, group) => total + group.page.total, 0)}</Badge>
      </div>
      {groups.length === 0 ? (
        <p className="mt-4 text-sm text-ink/45">{empty}</p>
      ) : (
        <div className="mt-4 space-y-3">
          {groups.map((group) => (
            <div key={group.key} className="rounded-xl border border-ink/10 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm font-semibold">
                  {group.link.config.displayName ?? group.link.apiName}
                </p>
                <Badge tone={group.page.total > 0 ? "accent" : "neutral"}>
                  {group.page.total}
                </Badge>
                <span className="font-mono text-[10px] text-ink/35">
                  {group.link.apiName}
                </span>
                <span className="ml-auto text-[10px] uppercase tracking-[0.14em] text-ink/35">
                  {group.direction === "outgoing" ? "outgoing" : "incoming"}
                </span>
              </div>
              {group.page.links.length === 0 ? (
                <p className="mt-2 text-xs text-ink/40">暂无关联对象。</p>
              ) : (
                <ul className="mt-2 divide-y divide-ink/5">
                  {group.page.links.map((link) => (
                    <li key={link.linkId} className="py-2 first:pt-0 last:pb-0">
                      <Link
                        href={`${basePath}/data/${encodeURIComponent(
                          link.object.objectType,
                        )}/${encodeURIComponent(link.object.primaryKey)}`}
                        className="flex flex-wrap items-center gap-2 text-xs hover:text-accent"
                      >
                        <span className="font-medium">{link.object.title}</span>
                        <span className="font-mono text-[10px] text-ink/35">
                          {link.object.objectType} · {link.object.primaryKey}
                        </span>
                        <span className="ml-auto text-ink/30">→</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
              {group.page.total > group.page.links.length ? (
                <p className="mt-2 text-[11px] text-ink/35">
                  仅显示前 {group.page.links.length} 条，共 {group.page.total} 条。
                </p>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
}
