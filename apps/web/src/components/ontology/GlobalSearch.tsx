"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Badge, Panel } from "@/components/ontology/ui";
import type { SearchHit, SearchResult } from "@/lib/api";

type GlobalSearchProps = {
  tenant: string;
  project: string;
  projectId: string;
  initialQuery?: string;
};

const KIND_LABEL: Record<string, string> = {
  object: "对象",
  object_type: "对象类型",
  action_type: "动作类型",
  link_type: "关系类型",
};

function hitHref(hit: SearchHit, basePath: string): string {
  if (hit.kind === "object" && hit.objectType && hit.primaryKey) {
    return `${basePath}/data/${encodeURIComponent(hit.objectType)}/${encodeURIComponent(
      hit.primaryKey,
    )}`;
  }
  if (hit.kind === "object_type") return `${basePath}/objects`;
  if (hit.kind === "action_type") return `${basePath}/actions`;
  return `${basePath}/links`;
}

function HitList({
  title,
  hits,
  basePath,
}: {
  title: string;
  hits: SearchHit[];
  basePath: string;
}) {
  if (hits.length === 0) return null;
  return (
    <Panel>
      <div className="flex items-center justify-between">
        <h3 className="text-base font-semibold">{title}</h3>
        <Badge>{hits.length}</Badge>
      </div>
      <ul className="mt-3 divide-y divide-ink/5">
        {hits.map((hit, index) => (
          <li key={`${hit.kind}-${hit.id}-${index}`} className="py-2">
            <Link
              href={hitHref(hit, basePath)}
              className="flex flex-wrap items-center justify-between gap-2 text-sm hover:text-accent"
            >
              <span className="font-medium">{hit.title || hit.id}</span>
              <span className="font-mono text-[11px] text-ink/45">
                {hit.subtitle ?? hit.apiName ?? hit.id}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

/** Cross-type global search across object instances and published schema. */
export function GlobalSearch({ tenant, project, projectId, initialQuery = "" }: GlobalSearchProps) {
  const [query, setQuery] = useState(initialQuery);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const basePath = `/w/${tenant}/p/${project}/ontology`;

  useEffect(() => {
    const cleaned = query.trim();
    if (!cleaned) {
      setResult(null);
      setError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(
          `/api/backend/v1/projects/${projectId}/search?q=${encodeURIComponent(cleaned)}`,
          { cache: "no-store" },
        );
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const payload = (await response.json()) as SearchResult;
        if (!cancelled) {
          setResult(payload);
          setError(null);
        }
      } catch (cause) {
        if (!cancelled) {
          setError(cause instanceof Error ? cause.message : "搜索失败");
          setResult(null);
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [query, projectId]);

  return (
    <div className="space-y-5">
      <Panel>
        <label className="block text-xs font-semibold text-ink/60" htmlFor="global-search">
          搜索全部对象与本体定义
        </label>
        <input
          id="global-search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="输入主键、标题、对象类型或动作类型名称…"
          autoFocus
          className="mt-2 w-full rounded-xl border border-ink/10 bg-white px-4 py-3 text-sm text-ink placeholder:text-ink/30 focus:border-ink/30 focus:outline-none"
        />
        <p className="mt-2 text-[11px] text-ink/40">
          同时检索对象实例、对象类型、动作类型和关系类型；对象实例搜索按当前角色可见性过滤。
        </p>
        {error ? <p className="mt-2 text-xs text-rose-700">搜索失败：{error}</p> : null}
        {loading ? <p className="mt-2 text-xs text-ink/45">搜索中…</p> : null}
      </Panel>

      {result ? (
        result.total === 0 ? (
          <Panel>
            <p className="text-sm text-ink/50">没有匹配「{result.query}」的结果。</p>
          </Panel>
        ) : (
          <div className="grid gap-5 lg:grid-cols-2">
            <HitList title={`${KIND_LABEL.object}实例`} hits={result.objects} basePath={basePath} />
            <HitList title={KIND_LABEL.object_type} hits={result.objectTypes} basePath={basePath} />
            <HitList title={KIND_LABEL.action_type} hits={result.actionTypes} basePath={basePath} />
            <HitList title={KIND_LABEL.link_type} hits={result.linkTypes} basePath={basePath} />
          </div>
        )
      ) : null}
    </div>
  );
}
