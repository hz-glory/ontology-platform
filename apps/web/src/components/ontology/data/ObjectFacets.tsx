import Link from "next/link";

import { Panel } from "@/components/ontology/ui";
import type { ObjectFacetResponse, ObjectFacetValue } from "@/lib/api";

type FacetField = {
  apiName: string;
  label: string;
};

type ObjectFacetsProps = {
  basePath: string;
  objectType: string;
  response: ObjectFacetResponse;
  fields: FacetField[];
  query: string;
  filters: string[];
  sorts: string[];
  columns: string[];
  limit: number;
};

export function ObjectFacets({
  basePath,
  objectType,
  response,
  fields,
  query,
  filters,
  sorts,
  columns,
  limit,
}: ObjectFacetsProps) {
  if (response.facets.length === 0) {
    return null;
  }
  const labels = new Map(fields.map((field) => [field.apiName, field.label]));

  return (
    <Panel className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
            筛选分面
          </p>
          <p className="mt-1 text-sm text-ink/60">
            基于当前搜索与筛选，点击分面值快速收窄结果；区间分面整段过滤，多值分面按元素计数。
          </p>
        </div>
        <span className="rounded-full border border-ink/10 bg-paper px-2.5 py-1 text-xs font-medium text-ink/50">
          {response.total} 条匹配
        </span>
      </div>

      <div className="space-y-3">
        {response.facets.map((facet) => {
          const hasFilter = filters.some((filter) =>
            filter.startsWith(`${facet.property}:`),
          );
          const kindLabel =
            facet.kind === "range"
              ? "区间"
              : facet.kind === "array"
                ? "多值"
                : null;
          return (
            <div key={facet.property} className="flex flex-wrap items-center gap-2">
              <span className="min-w-24 text-xs font-semibold text-ink/55">
                {labels.get(facet.property) ?? facet.property}
                {kindLabel ? (
                  <span className="ml-1.5 rounded bg-ink/5 px-1 py-0.5 text-[10px] font-medium text-ink/40">
                    {kindLabel}
                  </span>
                ) : null}
              </span>
              {facet.values.length === 0 ? (
                <span className="text-xs text-ink/35">没有可选值</span>
              ) : (
                facet.values.map((value) => (
                  <Link
                    key={`${facet.property}:${value.value}`}
                    href={facetHref(
                      { basePath, objectType, query, filters, sorts, columns, limit },
                      facet.property,
                      value,
                      facet.kind,
                    )}
                    className="inline-flex items-center gap-1.5 rounded-full border border-ink/10 bg-white px-3 py-1 text-xs text-ink/65 transition hover:border-accent/30 hover:bg-accent/5 hover:text-accent"
                  >
                    <span>{value.value}</span>
                    <span className="rounded-full bg-ink/5 px-1.5 py-0.5 text-[10px] font-semibold text-ink/45">
                      {value.count}
                    </span>
                  </Link>
                ))
              )}
              {hasFilter ? (
                <Link
                  href={clearFacetHref(
                    { basePath, objectType, query, filters, sorts, columns, limit },
                    facet.property,
                  )}
                  className="text-xs text-ink/35 hover:text-rose-600"
                >
                  清除本属性
                </Link>
              ) : null}
            </div>
          );
        })}
      </div>
    </Panel>
  );
}

type HrefContext = {
  basePath: string;
  objectType: string;
  query: string;
  filters: string[];
  sorts: string[];
  columns: string[];
  limit: number;
};

function facetHref(
  context: HrefContext,
  property: string,
  value: ObjectFacetValue,
  kind: string | undefined,
): string {
  const remaining = context.filters.filter(
    (filter) => !filter.startsWith(`${property}:`),
  );
  if (kind === "range" && typeof value.lower === "number" && typeof value.upper === "number") {
    const upperOperator = value.upperInclusive ? "lte" : "lt";
    return buildHref(context, [
      ...remaining,
      `${property}:gte:${value.lower}`,
      `${property}:${upperOperator}:${value.upper}`,
    ]);
  }
  return buildHref(context, [
    ...remaining,
    `${property}:eq:${value.value}`,
  ]);
}

function clearFacetHref(context: HrefContext, property: string): string {
  return buildHref(
    context,
    context.filters.filter((filter) => !filter.startsWith(`${property}:`)),
  );
}

function buildHref(context: HrefContext, filters: string[]): string {
  const params = new URLSearchParams();
  if (context.query) {
    params.set("q", context.query);
  }
  for (const filter of filters) {
    params.append("filter", filter);
  }
  for (const sort of context.sorts) {
    params.append("sort", sort);
  }
  if (context.columns.length > 0) {
    params.set("cols", context.columns.join(","));
  }
  params.set("limit", String(context.limit));
  return `${context.basePath}/data/${encodeURIComponent(context.objectType)}?${params.toString()}`;
}
