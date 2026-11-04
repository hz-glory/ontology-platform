import Link from "next/link";

import { Panel } from "@/components/ontology/ui";
import type { ObjectSet, ObjectSetDefinition } from "@/lib/api";

import { deleteObjectViewAction, saveObjectViewAction } from "@/app/w/[tenant]/p/[project]/ontology/data/saved-view-actions";

type SavedObjectViewsProps = {
  tenant: string;
  project: string;
  basePath: string;
  objectType: string;
  views: ObjectSet[];
  current: ObjectSetDefinition;
  redirectTo: string;
  canManage: boolean;
  error?: string;
};

export function SavedObjectViews({
  tenant,
  project,
  basePath,
  objectType,
  views,
  current,
  redirectTo,
  canManage,
  error,
}: SavedObjectViewsProps) {
  const listPath = `${basePath}/data/${encodeURIComponent(objectType)}`;

  return (
    <Panel className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
            已保存视图
          </p>
          <p className="mt-1 text-sm text-ink/60">
            保存当前搜索、筛选、排序和列配置，下次一键打开。
          </p>
        </div>
        <span className="rounded-full border border-ink/10 bg-paper px-2.5 py-1 text-xs font-medium text-ink/50">
          {views.length} 个视图
        </span>
      </div>

      {error ? (
        <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
          {error}
        </p>
      ) : null}

      {views.length === 0 ? (
        <p className="rounded-lg border border-dashed border-ink/10 px-3 py-2 text-xs text-ink/40">
          还没有保存的视图。配置好筛选和列后，在下方命名保存。
        </p>
      ) : (
        <ul className="divide-y divide-ink/5 rounded-xl border border-ink/10 bg-paper/40">
          {views.map((view) => (
            <li
              key={view.id}
              className="flex flex-col gap-2 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <Link
                  href={viewHref(listPath, view.definition)}
                  className="text-sm font-semibold text-ink hover:text-accent"
                >
                  {view.displayName}
                </Link>
                <p className="mt-0.5 truncate text-xs text-ink/45">
                  {describeDefinition(view.definition)}
                </p>
              </div>
              {canManage ? (
                <form action={deleteObjectViewAction} className="shrink-0">
                  <input type="hidden" name="tenant" value={tenant} />
                  <input type="hidden" name="project" value={project} />
                  <input type="hidden" name="objectType" value={objectType} />
                  <input type="hidden" name="objectSetId" value={view.id} />
                  <input type="hidden" name="revision" value={view.revision} />
                  <input type="hidden" name="redirectTo" value={redirectTo} />
                  <button
                    type="submit"
                    className="rounded-lg px-2 py-1 text-xs text-ink/40 hover:bg-rose-50 hover:text-rose-600"
                  >
                    删除
                  </button>
                </form>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      {canManage ? (
        <form
          action={saveObjectViewAction}
          className="grid gap-2 rounded-xl border border-ink/10 bg-paper/40 p-3 sm:grid-cols-[1fr_1fr_auto]"
        >
          <input type="hidden" name="tenant" value={tenant} />
          <input type="hidden" name="project" value={project} />
          <input type="hidden" name="objectType" value={objectType} />
          <input type="hidden" name="redirectTo" value={redirectTo} />
          <input type="hidden" name="query" value={current.query} />
          {current.filters.map((filter, index) => (
            <input
              key={`filter-${index}`}
              type="hidden"
              name="filter"
              value={`${filter.property}:${filter.operator}:${filter.value}`}
            />
          ))}
          {current.sorts.map((sort, index) => (
            <input
              key={`sort-${index}`}
              type="hidden"
              name="sort"
              value={`${sort.property}:${sort.direction}`}
            />
          ))}
          <input type="hidden" name="columns" value={current.columns.join(",")} />
          <input
            name="displayName"
            placeholder="视图名称，例如「活跃供应商」"
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs outline-none focus:border-accent/40"
          />
          <input
            name="description"
            placeholder="描述（可选）"
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs outline-none focus:border-accent/40"
          />
          <button
            type="submit"
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            保存当前视图
          </button>
        </form>
      ) : null}
    </Panel>
  );
}

function viewHref(listPath: string, definition: ObjectSetDefinition): string {
  const params = new URLSearchParams();
  if (definition.query) {
    params.set("q", definition.query);
  }
  for (const filter of definition.filters) {
    params.append("filter", `${filter.property}:${filter.operator}:${filter.value}`);
  }
  for (const sort of definition.sorts) {
    params.append("sort", `${sort.property}:${sort.direction}`);
  }
  if (definition.columns.length > 0) {
    params.set("cols", definition.columns.join(","));
  }
  const queryString = params.toString();
  return queryString ? `${listPath}?${queryString}` : listPath;
}

function describeDefinition(definition: ObjectSetDefinition): string {
  const parts: string[] = [];
  if (definition.query) {
    parts.push(`搜索「${definition.query}」`);
  }
  if (definition.filters.length > 0) {
    parts.push(
      definition.filters
        .map((filter) => `${filter.property} ${filter.operator} ${filter.value}`)
        .join(" · "),
    );
  }
  if (definition.sorts.length > 0) {
    parts.push(
      definition.sorts
        .map((sort) => `${sort.property} ${sort.direction}`)
        .join(" · "),
    );
  }
  if (parts.length === 0) {
    return "全部对象";
  }
  return parts.join(" · ");
}
