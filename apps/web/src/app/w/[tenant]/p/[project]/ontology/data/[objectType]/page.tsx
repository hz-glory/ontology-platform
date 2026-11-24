import Link from "next/link";
import { notFound } from "next/navigation";

import { ObjectListControls } from "@/components/ontology/data/ObjectListControls";
import { BatchObjectTable } from "@/components/ontology/data/BatchObjectTable";
import { ObjectFacets } from "@/components/ontology/data/ObjectFacets";
import { SavedObjectViews } from "@/components/ontology/data/SavedObjectViews";
import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchObjectEntries, fetchObjectFacets, fetchObjectSets, isApiError } from "@/lib/api";
import { backendDownloadHref } from "@/lib/downloads";
import type {
  ObjectFacetResponse,
  ObjectListResponse,
  ObjectSet,
  ObjectSetDefinition,
} from "@/lib/api";
import {
  getDevContext,
  getPublishedSharedPropertyTypes,
  loadPublishedActionTypes,
  loadPublishedObjectTypes,
  ontologyBasePath,
} from "@/lib/ontology";
import {
  canWriteObjectType,
  defaultListColumns,
  facetCandidateFields,
  filterableFields,
  formatFilter,
  formatSort,
  listColumnFields,
  objectFields,
  objectTypeLabel,
  parseFilters,
  parseSorts,
  riskTier,
} from "@/lib/object-data";

export const dynamic = "force-dynamic";

type ObjectDataPageProps = {
  params: Promise<{ tenant: string; project: string; objectType: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

export default async function ObjectDataPage({
  params,
  searchParams,
}: ObjectDataPageProps) {
  const { tenant, project, objectType: objectTypeName } = await params;
  const sp = await searchParams;
  const context = await getDevContext(tenant, project);
  const [objectTypes, sharedTypes, actionTypes] = await Promise.all([
    loadPublishedObjectTypes(context.project.id),
    getPublishedSharedPropertyTypes(context.project.id),
    loadPublishedActionTypes(context.project.id),
  ]);
  const objectType = objectTypes.find((candidate) => candidate.apiName === objectTypeName);
  if (!objectType) {
    notFound();
  }

  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  const allFields = objectFields(objectType, sharedTypes);
  const columnFields = listColumnFields(objectType, sharedTypes);
  const filterFields = filterableFields(allFields);
  const hasColumnsParam = Object.prototype.hasOwnProperty.call(sp, "cols");
  const requestedColumns = values(sp.cols)
    .flatMap((value) => value.split(","))
    .filter((value) => columnFields.some((field) => field.apiName === value));
  const columns = (
    hasColumnsParam ? requestedColumns : defaultListColumns(columnFields)
  ).slice(0, 5);

  const query = firstValue(sp.q)?.trim() ?? "";
  const filterParams = values(sp.filter);
  const sortParams = values(sp.sort);
  const derivedProperties = new Set(
    allFields.filter((field) => field.derived).map((field) => field.apiName),
  );
  const filters = parseFilters(filterParams).filter(
    (filter) => !derivedProperties.has(filter.property),
  );
  const sorts = parseSorts(sortParams).filter(
    (sort) => !derivedProperties.has(sort.property),
  );
  const effectiveFilterParams = filters.map(formatFilter);
  const effectiveSortParams = sorts.map(formatSort);
  const limit = clampInt(firstValue(sp.limit), 50, 1, 200);
  const offset = Math.max(0, clampInt(firstValue(sp.offset), 0, 0, Number.MAX_SAFE_INTEGER));
  const showArchived = firstValue(sp.archived) === "1";

  let page: ObjectListResponse;
  try {
    page = await fetchObjectEntries(context.project.id, objectType.apiName, {
      query: query || undefined,
      filters: effectiveFilterParams,
      sorts: effectiveSortParams,
      limit,
      offset,
      includeArchived: showArchived,
    });
  } catch (error) {
    if (isApiError(error, "INVALID_FILTER")) {
      return (
        <div className="space-y-6">
          <PageHeader
            eyebrow="Object data"
            title={objectTypeLabel(objectType)}
            description="筛选条件无效，查询没有执行。"
          />
          <Panel className="border-rose-200 bg-rose-50/70">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="danger">INVALID_FILTER</Badge>
              <p className="text-sm font-semibold text-rose-900">{error.message}</p>
            </div>
            <p className="mt-2 text-sm leading-6 text-rose-900/70">
              筛选格式为 <code className="font-mono">property:operator:value</code>，
              operator 支持 eq / neq / in / contains / gt / gte / lt / lte；排序格式为{" "}
              <code className="font-mono">property:asc|desc</code>。
            </p>
            <Link
              href={`${basePath}/data/${encodeURIComponent(objectType.apiName)}`}
              className="mt-4 inline-flex rounded-lg bg-rose-600 px-3 py-2 text-xs font-semibold text-white"
            >
              清除筛选
            </Link>
          </Panel>
        </div>
      );
    }
    throw error;
  }

  const canWrite = canWriteObjectType(objectType);
  const savedViews = await loadSavedViews(context.project.id, objectType.apiName);
  const facetFields = facetCandidateFields(allFields).slice(0, 3);
  const facetResponse = await loadFacets(
    context.project.id,
    objectType.apiName,
    query,
    effectiveFilterParams,
    facetFields.map((field) => field.apiName),
  );
  const currentDefinition: ObjectSetDefinition = {
    query,
    filters: filters.map((filter) => ({
      property: filter.property,
      operator: filter.operator as ObjectSetDefinition["filters"][number]["operator"],
      value: filter.value,
    })),
    sorts,
    columns,
  };
  const redirectParams = new URLSearchParams();
  if (query) {
    redirectParams.set("q", query);
  }
  for (const filter of effectiveFilterParams) {
    redirectParams.append("filter", filter);
  }
  for (const sort of effectiveSortParams) {
    redirectParams.append("sort", sort);
  }
  if (columns.length > 0) {
    redirectParams.set("cols", columns.join(","));
  }
  redirectParams.set("limit", String(limit));
  const listPath = `${basePath}/data/${encodeURIComponent(objectType.apiName)}`;
  const archivedToggleParams = new URLSearchParams(redirectParams);
  if (showArchived) {
    archivedToggleParams.delete("archived");
  } else {
    archivedToggleParams.set("archived", "1");
  }
  const archivedToggleHref = `${listPath}?${archivedToggleParams.toString()}`;
  if (showArchived) {
    redirectParams.set("archived", "1");
  }
  const redirectTo = `${listPath}?${redirectParams.toString()}`;
  const exportParams = new URLSearchParams(redirectParams);
  exportParams.delete("limit");
  exportParams.delete("archived");
  const exportHref = backendDownloadHref(
    `/v1/projects/${context.project.id}/objects/${encodeURIComponent(
      objectType.apiName,
    )}/export.csv`,
    exportParams,
  );
  const savedViewError = firstValue(sp.savedViewError);
  const risky = ["high", "critical"].includes(riskTier(objectType));
  const titleKey = objectType.titleKey || objectType.primaryKey;
  const columnDefinitions = columns
    .map((apiName) => columnFields.find((field) => field.apiName === apiName))
    .filter((field): field is NonNullable<typeof field> => Boolean(field));
  const batchActions = actionTypes.filter(
    (action) =>
      action.targetObjectType === objectType.apiName &&
      (action.config.parameters ?? []).some(
        (parameter) =>
          parameter.dataType?.type === "objectRef" &&
          parameter.dataType.objectType === objectType.apiName &&
          !parameter.multiple,
      ),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Object data"
        title={objectTypeLabel(objectType)}
        description={
          objectType.config.description ??
          "浏览、搜索和维护该对象类型的实例数据。"
        }
        actions={
          <>
            <Badge>{page.total} 条对象</Badge>
            <Badge tone={risky ? "warning" : "neutral"}>risk {riskTier(objectType)}</Badge>
            <Link
              href={archivedToggleHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
              title="切换是否显示已归档对象"
            >
              {showArchived ? "隐藏已归档" : "显示已归档"}
            </Link>
            <a
              href={exportHref}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
              title="按当前搜索、筛选、排序和列配置导出 CSV"
            >
              导出 CSV
            </a>
            <Link
              href={`${basePath}/data`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
            >
              全部对象类型
            </Link>
            {canWrite ? (
              <Link
                href={`${basePath}/data/${encodeURIComponent(objectType.apiName)}/new`}
                className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
              >
                新建 {objectTypeLabel(objectType)}
              </Link>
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
            流程维护数据；Web 只提供只读浏览。
          </p>
        </Panel>
      ) : null}

      <ObjectListControls
        basePath={basePath}
        objectType={objectType.apiName}
        query={query}
        filters={filters}
        sorts={sorts}
        columns={columns}
        filterFields={filterFields}
        columnFields={columnFields}
        limit={limit}
      />

      <SavedObjectViews
        tenant={context.tenant.slug}
        project={context.project.slug}
        basePath={basePath}
        objectType={objectType.apiName}
        views={savedViews}
        current={currentDefinition}
        redirectTo={redirectTo}
        canManage={canWrite}
        error={savedViewError}
      />

      {facetResponse && facetFields.length > 0 ? (
        <ObjectFacets
          basePath={basePath}
          objectType={objectType.apiName}
          response={facetResponse}
          fields={facetFields.map((field) => ({
            apiName: field.apiName,
            label: field.label,
          }))}
          query={query}
          filters={effectiveFilterParams}
          sorts={effectiveSortParams}
          columns={columns}
          limit={limit}
        />
      ) : null}

      {page.items.length === 0 ? (
        <EmptyState
          title={query || filters.length > 0 ? "没有匹配的对象" : "还没有对象数据"}
          description={
            query || filters.length > 0
              ? "调整搜索、筛选或排序条件，或清除筛选后重试。"
              : "可以手工新建第一条记录，或通过 CSV 导入批量写入。"
          }
          action={
            <div className="flex flex-wrap items-center gap-2">
              {canWrite ? (
                <Link
                  href={`${basePath}/data/${encodeURIComponent(objectType.apiName)}/new`}
                  className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white"
                >
                  手工新建
                </Link>
              ) : null}
              <Link
                href={`${basePath}/data/${encodeURIComponent(objectType.apiName)}`}
                className="rounded-lg border border-ink/10 bg-white px-4 py-2 text-sm font-semibold text-ink"
              >
                清除筛选
              </Link>
            </div>
          }
        />
      ) : (
        <div className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <BatchObjectTable
            tenant={context.tenant.slug}
            project={context.project.slug}
            basePath={basePath}
            objectType={objectType.apiName}
            titleKey={titleKey}
            primaryKeyName={objectType.primaryKey}
            items={page.items}
            columns={columnDefinitions.map((field) => ({
              apiName: field.apiName,
              label: field.label,
            }))}
            actions={batchActions}
            sharedTypes={sharedTypes}
            showArchived={showArchived}
          />
          <div className="flex flex-col gap-2 border-t border-ink/10 px-5 py-3 text-xs text-ink/50 sm:flex-row sm:items-center sm:justify-between">
            <p>
              第 {page.total === 0 ? 0 : offset + 1}–
              {Math.min(offset + page.items.length, page.total)} 条，共 {page.total} 条
            </p>
            <div className="flex items-center gap-2">
              {offset > 0 ? (
                <Link
                  href={pageHref(basePath, objectType.apiName, sp, {
                    limit,
                    offset: Math.max(0, offset - limit),
                  })}
                  className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                >
                  上一页
                </Link>
              ) : null}
              {offset + page.items.length < page.total ? (
                <Link
                  href={pageHref(basePath, objectType.apiName, sp, {
                    limit,
                    offset: offset + limit,
                  })}
                  className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 font-medium hover:bg-ink/5"
                >
                  下一页
                </Link>
              ) : null}
            </div>
          </div>
        </div>
      )}

      <Panel className="bg-ink text-white">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-white/45">
          CSV import
        </p>
        <p className="mt-2 text-sm leading-6 text-white/65">
          CSV 批量导入使用以下 REST 端点：
          <code className="ml-1 rounded bg-white/10 px-1.5 py-0.5 font-mono text-xs">
            POST /api/v1/projects/{context.project.id}/imports
          </code>
          。导入支持 insert / upsert、行级错误报告和关系物化。
        </p>
      </Panel>
    </div>
  );
}

function values(value: string | string[] | undefined): string[] {
  if (Array.isArray(value)) {
    return value;
  }
  return value ? [value] : [];
}

async function loadSavedViews(projectId: string, objectType: string): Promise<ObjectSet[]> {
  try {
    return (await fetchObjectSets(projectId, objectType)).items;
  } catch {
    return [];
  }
}

async function loadFacets(
  projectId: string,
  objectType: string,
  query: string,
  filters: string[],
  facets: string[],
): Promise<ObjectFacetResponse | null> {
  if (facets.length === 0) {
    return null;
  }
  try {
    return await fetchObjectFacets(projectId, objectType, {
      query: query || undefined,
      filters,
      facets,
      limit: 5,
    });
  } catch {
    return null;
  }
}

function firstValue(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function clampInt(
  value: string | undefined,
  fallback: number,
  minimum: number,
  maximum: number,
): number {
  const parsed = value ? Number.parseInt(value, 10) : Number.NaN;
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.min(Math.max(parsed, minimum), maximum);
}

function pageHref(
  basePath: string,
  objectType: string,
  sp: Record<string, string | string[] | undefined>,
  next: { limit: number; offset: number },
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(sp)) {
    if (key === "limit" || key === "offset") {
      continue;
    }
    if (key === "cols") {
      params.set("cols", values(value).join(","));
      continue;
    }
    for (const item of values(value)) {
      if (item !== "") {
        params.append(key, item);
      }
    }
  }
  params.set("limit", String(next.limit));
  params.set("offset", String(next.offset));
  return `${basePath}/data/${encodeURIComponent(objectType)}?${params.toString()}`;
}
