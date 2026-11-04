"use client";

import { useEffect, useState, useTransition } from "react";
import type { FormEvent } from "react";
import { useRouter } from "next/navigation";

import { Badge } from "@/components/ontology/ui";
import type { FilterValue, ObjectField, SortValue } from "@/lib/object-data";
import { formatFilter, formatSort, operatorsForField } from "@/lib/object-data";

type ObjectListControlsProps = {
  basePath: string;
  objectType: string;
  query: string;
  filters: FilterValue[];
  sorts: SortValue[];
  columns: string[];
  filterFields: ObjectField[];
  columnFields: ObjectField[];
  limit: number;
};

const EMPTY_FILTER: FilterValue = { property: "", operator: "eq", value: "" };
const EMPTY_SORT: SortValue = { property: "", direction: "asc" };

export function ObjectListControls({
  basePath,
  objectType,
  query,
  filters,
  sorts,
  columns,
  filterFields,
  columnFields,
  limit,
}: ObjectListControlsProps) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [search, setSearch] = useState(query);
  const [filterRows, setFilterRows] = useState<FilterValue[]>(filters);
  const [sortRows, setSortRows] = useState<SortValue[]>(sorts);
  const [selectedColumns, setSelectedColumns] = useState<string[]>(columns);
  const [columnError, setColumnError] = useState<string | null>(null);

  const filterSignature = filters.map(formatFilter).join("|");
  const sortSignature = sorts.map(formatSort).join("|");
  const columnSignature = columns.join(",");
  const sortableFields = columnFields.filter((field) => !field.derived);

  useEffect(() => setSearch(query), [query]);
  useEffect(() => setFilterRows(filters), [filterSignature, filters]);
  useEffect(() => setSortRows(sorts), [sortSignature, sorts]);
  useEffect(() => setSelectedColumns(columns), [columnSignature, columns]);

  function navigate(next: {
    search: string;
    filters: FilterValue[];
    sorts: SortValue[];
    columns: string[];
  }) {
    const params = new URLSearchParams();
    const trimmed = next.search.trim();
    if (trimmed) {
      params.set("q", trimmed);
    }
    for (const filter of next.filters) {
      if (filter.property && filter.value !== "") {
        params.append("filter", formatFilter(filter));
      }
    }
    for (const sort of next.sorts) {
      if (sort.property) {
        params.append("sort", formatSort(sort));
      }
    }
    params.set("cols", next.columns.join(","));
    params.set("limit", String(limit));
    const queryString = params.toString();
    startTransition(() => {
      router.push(
        `${basePath}/data/${encodeURIComponent(objectType)}${queryString ? `?${queryString}` : ""}`,
      );
    });
  }

  function apply(event?: FormEvent) {
    event?.preventDefault();
    navigate({
      search,
      filters: filterRows,
      sorts: sortRows,
      columns: selectedColumns,
    });
  }

  function reset() {
    setSearch("");
    setFilterRows([]);
    setSortRows([]);
    setSelectedColumns([]);
    startTransition(() => {
      router.push(`${basePath}/data/${encodeURIComponent(objectType)}`);
    });
  }

  function addFilter() {
    if (filterRows.length >= 5 || filterFields.length === 0) {
      return;
    }
    const field = filterFields[0];
    setFilterRows((current) => [
      ...current,
      {
        property: field.apiName,
        operator: operatorsForField(field)[0]?.value ?? "eq",
        value: "",
      },
    ]);
  }

  function updateFilter(index: number, patch: Partial<FilterValue>) {
    setFilterRows((current) =>
      current.map((row, rowIndex) => (rowIndex === index ? { ...row, ...patch } : row)),
    );
  }

  function addSort() {
    if (sortRows.length >= 2 || sortableFields.length === 0) {
      return;
    }
    setSortRows((current) => [
      ...current,
      { property: sortableFields[0].apiName, direction: "asc" },
    ]);
  }

  function toggleColumn(apiName: string) {
    setColumnError(null);
    setSelectedColumns((current) => {
      if (current.includes(apiName)) {
        return current.filter((item) => item !== apiName);
      }
      if (current.length >= 5) {
        setColumnError("最多选择 5 个配置列。");
        return current;
      }
      return [...current, apiName];
    });
  }

  const activeFilterCount = filters.length;
  const activeSortCount = sorts.length;

  return (
    <section className="rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
      <form onSubmit={apply} className="space-y-4">
        <div className="flex flex-col gap-3 md:flex-row md:items-center">
          <label className="relative flex-1">
            <span className="sr-only">搜索标题、主键或文本属性</span>
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索标题、主键或属性…"
              className="w-full rounded-xl border border-ink/10 bg-paper px-4 py-2.5 text-sm outline-none transition focus:border-accent/40 focus:bg-white"
            />
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              disabled={pending}
              className="rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
            >
              {pending ? "加载中…" : "搜索 / 应用"}
            </button>
            <button
              type="button"
              onClick={reset}
              className="rounded-lg border border-ink/10 px-3 py-2 text-xs font-medium text-ink/60 hover:bg-ink/5"
            >
              重置
            </button>
            <Badge tone={activeFilterCount ? "accent" : "neutral"}>
              {activeFilterCount} 个筛选
            </Badge>
            <Badge tone={activeSortCount ? "accent" : "neutral"}>
              {activeSortCount} 个排序
            </Badge>
          </div>
        </div>

        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                筛选条件（最多 5 个）
              </p>
              <button
                type="button"
                onClick={addFilter}
                disabled={filterRows.length >= 5 || filterFields.length === 0}
                className="text-xs font-semibold text-accent disabled:text-ink/25"
              >
                + 添加筛选
              </button>
            </div>
            <div className="mt-2 space-y-2">
              {filterRows.length === 0 ? (
                <p className="rounded-lg border border-dashed border-ink/10 px-3 py-2 text-xs text-ink/40">
                  暂无筛选，默认显示全部对象。
                </p>
              ) : (
                filterRows.map((row, index) => {
                  const field = filterFields.find(
                    (candidate) => candidate.apiName === row.property,
                  );
                  const operators = field ? operatorsForField(field) : [];
                  return (
                    <div
                      key={`${row.property}-${index}`}
                      className="grid gap-2 rounded-xl border border-ink/10 bg-paper/60 p-2 sm:grid-cols-[1fr_auto_1fr_auto]"
                    >
                      <select
                        aria-label="筛选属性"
                        value={row.property}
                        onChange={(event) => {
                          const nextField = filterFields.find(
                            (candidate) => candidate.apiName === event.target.value,
                          );
                          updateFilter(index, {
                            property: event.target.value,
                            operator: nextField
                              ? (operatorsForField(nextField)[0]?.value ?? "eq")
                              : "eq",
                          });
                        }}
                        className="rounded-lg border border-ink/10 bg-white px-2 py-1.5 text-xs"
                      >
                        {filterFields.map((candidate) => (
                          <option key={candidate.apiName} value={candidate.apiName}>
                            {candidate.label}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="筛选操作符"
                        value={row.operator}
                        onChange={(event) =>
                          updateFilter(index, { operator: event.target.value })
                        }
                        className="rounded-lg border border-ink/10 bg-white px-2 py-1.5 text-xs"
                      >
                        {operators.map((operator) => (
                          <option key={operator.value} value={operator.value}>
                            {operator.label}
                          </option>
                        ))}
                      </select>
                      <input
                        aria-label="筛选值"
                        value={row.value}
                        onChange={(event) =>
                          updateFilter(index, { value: event.target.value })
                        }
                        placeholder={row.operator === "in" ? "a,b,c" : "筛选值"}
                        className="rounded-lg border border-ink/10 bg-white px-2 py-1.5 text-xs"
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setFilterRows((current) =>
                            current.filter((_, rowIndex) => rowIndex !== index),
                          )
                        }
                        className="rounded-lg px-2 text-xs text-ink/40 hover:bg-rose-50 hover:text-rose-600"
                      >
                        移除
                      </button>
                    </div>
                  );
                })
              )}
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs font-semibold uppercase tracking-[0.16em] text-ink/45">
                排序（最多 2 个）
              </p>
              <button
                type="button"
                onClick={addSort}
                disabled={sortRows.length >= 2 || sortableFields.length === 0}
                className="text-xs font-semibold text-accent disabled:text-ink/25"
              >
                + 添加排序
              </button>
            </div>
            <div className="mt-2 space-y-2">
              {sortRows.length === 0 ? (
                <p className="rounded-lg border border-dashed border-ink/10 px-3 py-2 text-xs text-ink/40">
                  默认按更新时间倒序。
                </p>
              ) : (
                sortRows.map((row, index) => (
                  <div
                    key={`${row.property}-${index}`}
                    className="grid gap-2 rounded-xl border border-ink/10 bg-paper/60 p-2 sm:grid-cols-[1fr_auto_auto]"
                  >
                    <select
                      aria-label="排序属性"
                      value={row.property}
                      onChange={(event) =>
                        setSortRows((current) =>
                          current.map((item, rowIndex) =>
                            rowIndex === index
                              ? { ...item, property: event.target.value }
                              : item,
                          ),
                        )
                      }
                      className="rounded-lg border border-ink/10 bg-white px-2 py-1.5 text-xs"
                    >
                      {sortableFields.map((candidate) => (
                        <option key={candidate.apiName} value={candidate.apiName}>
                          {candidate.label}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="排序方向"
                      value={row.direction}
                      onChange={(event) =>
                        setSortRows((current) =>
                          current.map((item, rowIndex) =>
                            rowIndex === index
                              ? {
                                  ...item,
                                  direction: event.target.value as "asc" | "desc",
                                }
                              : item,
                          ),
                        )
                      }
                      className="rounded-lg border border-ink/10 bg-white px-2 py-1.5 text-xs"
                    >
                      <option value="asc">升序</option>
                      <option value="desc">降序</option>
                    </select>
                    <button
                      type="button"
                      onClick={() =>
                        setSortRows((current) =>
                          current.filter((_, rowIndex) => rowIndex !== index),
                        )
                      }
                      className="rounded-lg px-2 text-xs text-ink/40 hover:bg-rose-50 hover:text-rose-600"
                    >
                      移除
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <details className="rounded-xl border border-ink/10 bg-paper/50 px-3 py-2">
          <summary className="cursor-pointer text-xs font-semibold text-ink/60">
            配置列（标题键固定显示，最多 5 列）
          </summary>
          <div className="mt-3 flex flex-wrap gap-2">
            {columnFields.length === 0 ? (
              <p className="text-xs text-ink/40">该对象类型没有额外属性列。</p>
            ) : (
              columnFields.map((field) => {
                const checked = selectedColumns.includes(field.apiName);
                return (
                  <label
                    key={field.apiName}
                    className={`inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-xs ${
                      checked
                        ? "border-accent/30 bg-accent/10 text-accent"
                        : "border-ink/10 bg-white text-ink/60"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleColumn(field.apiName)}
                      className="h-3 w-3"
                    />
                    {field.label}
                  </label>
                );
              })
            )}
          </div>
          {columnError ? (
            <p className="mt-2 text-xs text-rose-600">{columnError}</p>
          ) : null}
        </details>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={pending}
            className="rounded-lg bg-accent px-4 py-2 text-xs font-semibold text-white disabled:opacity-50"
          >
            {pending ? "应用中…" : "应用筛选 / 排序 / 列"}
          </button>
        </div>
      </form>
    </section>
  );
}
