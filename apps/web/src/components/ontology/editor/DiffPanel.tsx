import type { DiffGroup, DiffItem, OntologyDiff } from "@/lib/api";

import { Badge, InlineCode } from "@/components/ontology/ui";

const COLLECTIONS: Array<{
  key:
    | "objectTypes"
    | "linkTypes"
    | "actionTypes"
    | "sharedPropertyTypes"
    | "interfaces"
    | "queryTypes";
  label: string;
}> = [
  { key: "objectTypes", label: "对象类型" },
  { key: "linkTypes", label: "关系类型" },
  { key: "actionTypes", label: "动作类型" },
  { key: "sharedPropertyTypes", label: "共享属性" },
  { key: "interfaces", label: "接口" },
  { key: "queryTypes", label: "查询" },
];

export function DiffPanel({ diff }: { diff: OntologyDiff }) {
  return (
    <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
        <div>
          <h3 className="text-sm font-semibold">Draft vs published</h3>
          <p className="mt-0.5 text-xs text-ink/45">基准：最新 published 版本</p>
        </div>
        <Badge tone={diff.summary.total === 0 ? "success" : "accent"}>
          {diff.summary.total} changes
        </Badge>
      </header>

      <div className="max-h-[32rem] space-y-4 overflow-y-auto p-4">
        <div className="flex flex-wrap gap-2">
          <Badge tone="success">新增 {diff.summary.added}</Badge>
          <Badge tone="danger">删除 {diff.summary.removed}</Badge>
          <Badge tone="warning">变更 {diff.summary.changed}</Badge>
        </div>

        {diff.summary.total === 0 ? (
          <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            draft 与 published 没有差异。
          </p>
        ) : (
          COLLECTIONS.map((collection) => (
            <CollectionGroup
              key={collection.key}
              label={collection.label}
              group={diff[collection.key]}
            />
          ))
        )}
      </div>
    </section>
  );
}

function CollectionGroup({ label, group }: { label: string; group: DiffGroup }) {
  const total = group.added.length + group.removed.length + group.changed.length;
  if (total === 0) {
    return null;
  }

  return (
    <section>
      <h4 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-[0.14em] text-ink/40">
        {label}
        <span className="font-mono text-[0.7rem] text-ink/30">{total}</span>
      </h4>
      <ul className="mt-2 space-y-1.5">
        {group.added.map((item) => (
          <DiffRow key={`added-${item.apiName}`} item={item} change="added" />
        ))}
        {group.removed.map((item) => (
          <DiffRow key={`removed-${item.apiName}`} item={item} change="removed" />
        ))}
        {group.changed.map((item) => (
          <DiffRow key={`changed-${item.apiName}`} item={item} change="changed" />
        ))}
      </ul>
    </section>
  );
}

function DiffRow({ item, change }: { item: DiffItem; change: "added" | "removed" | "changed" }) {
  const tone = change === "added" ? "success" : change === "removed" ? "danger" : "warning";
  const prefix = change === "added" ? "+" : change === "removed" ? "−" : "~";
  const changedPaths = item.changes.map((field) => field.path).filter(Boolean);

  return (
    <li className="rounded-lg border border-ink/5 bg-ink/[0.015] px-3 py-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={tone}>{prefix}</Badge>
        <InlineCode>{item.apiName}</InlineCode>
        <span className="text-xs text-ink/40">{item.kind}</span>
      </div>
      {changedPaths.length > 0 ? (
        <p className="mt-1.5 break-all text-xs leading-5 text-ink/50">
          {changedPaths.slice(0, 6).join(" · ")}
          {changedPaths.length > 6 ? ` · +${changedPaths.length - 6}` : ""}
        </p>
      ) : null}
    </li>
  );
}
