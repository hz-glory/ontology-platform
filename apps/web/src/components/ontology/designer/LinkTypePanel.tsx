"use client";

import { useState } from "react";

import { LinkTypeForm } from "@/components/ontology/designer/LinkTypeForm";
import { Badge } from "@/components/ontology/ui";
import {
  CARDINALITY_LABELS,
  clonePack,
  getLinkTypes,
  getObjectTypes,
  linkReferenceIssues,
  uniqueTypeName,
} from "@/lib/ontology-designer";
import type {
  LinkTypeDefinition,
  ObjectTypeDefinition,
  OntologyPack,
} from "@/lib/ontology-designer";

type LinkTypePanelProps = {
  pack: OntologyPack;
  savedPack: OntologyPack;
  disabled: boolean;
  onPackChange: (pack: OntologyPack) => void;
  onClearResult: () => void;
};

export function LinkTypePanel({
  pack,
  savedPack,
  disabled,
  onPackChange,
  onClearResult,
}: LinkTypePanelProps) {
  const [selectedApiName, setSelectedApiName] = useState(
    getLinkTypes(pack)[0]?.apiName ?? "",
  );

  const linkTypes = getLinkTypes(pack);
  const objectTypes = getObjectTypes(pack);
  const savedNames = new Set(getLinkTypes(savedPack).map((item) => item.apiName));
  const activeApiName = linkTypes.some((item) => item.apiName === selectedApiName)
    ? selectedApiName
    : (linkTypes[0]?.apiName ?? "");
  const selected = linkTypes.find((item) => item.apiName === activeApiName);
  const isNewLinkType = selected ? !savedNames.has(selected.apiName) : false;
  const selectedIssues = selected ? linkReferenceIssues(pack, selected) : [];
  const issueCount = linkTypes.filter(
    (item) => linkReferenceIssues(pack, item).length > 0,
  ).length;

  function replaceSelected(next: LinkTypeDefinition) {
    if (!selected) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    const current = getLinkTypes(clone);
    const index = current.findIndex((item) => item.apiName === previousApiName);
    if (index < 0) {
      current.push(next);
    } else {
      current[index] = next;
    }
    clone.spec.linkTypes = current;
    onPackChange(clone);
    onClearResult();
  }

  function renameSelected(nextApiName: string) {
    if (!selected || nextApiName === selected.apiName) {
      return;
    }
    if (linkTypes.some((item) => item.apiName === nextApiName)) {
      return;
    }
    replaceSelected({ ...selected, apiName: nextApiName });
    setSelectedApiName(nextApiName);
  }

  function addLinkType() {
    if (objectTypes.length === 0) {
      return;
    }
    const apiName = uniqueTypeName(
      "NewLink",
      linkTypes.map((item) => item.apiName),
    );
    const fromObject = objectTypes[0];
    const toObject = objectTypes[1] ?? objectTypes[0];
    const nextLink: LinkTypeDefinition = {
      apiName,
      displayName: "New relationship",
      description: "",
      status: "active",
      from: fromObject.apiName,
      to: toObject.apiName,
      cardinality: "many_to_one",
      foreignKey: {
        fromProperty: defaultPropertyName(fromObject),
        toProperty: defaultPropertyName(toObject),
      },
    };
    const clone = clonePack(pack);
    clone.spec.linkTypes = [...getLinkTypes(clone), nextLink];
    onPackChange(clone);
    setSelectedApiName(apiName);
    onClearResult();
  }

  function removeSelected() {
    if (!selected) {
      return;
    }
    const removedApiName = selected.apiName;
    const clone = clonePack(pack);
    clone.spec.linkTypes = getLinkTypes(clone).filter(
      (item) => item.apiName !== removedApiName,
    );
    onPackChange(clone);
    const remaining = linkTypes.filter((item) => item.apiName !== removedApiName);
    setSelectedApiName(remaining[0]?.apiName ?? "");
    onClearResult();
  }

  return (
    <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="space-y-4">
        <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <header className="flex items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">关系类型</h2>
              <p className="mt-0.5 text-xs text-ink/40">
                {linkTypes.length} 个
                {issueCount > 0 ? ` · ${issueCount} 个引用问题` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={addLinkType}
              disabled={disabled || objectTypes.length === 0}
              className="rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              + 新建关系
            </button>
          </header>
          <nav aria-label="关系类型列表" className="max-h-[52rem] space-y-1 overflow-y-auto p-2">
            {linkTypes.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs leading-5 text-ink/45">
                当前没有关系类型。先创建对象类型，再添加关系。
              </p>
            ) : null}
            {linkTypes.map((item) => {
              const active = item.apiName === activeApiName;
              const isNew = !savedNames.has(item.apiName);
              const issues = linkReferenceIssues(pack, item);
              return (
                <button
                  key={item.apiName}
                  type="button"
                  onClick={() => {
                    setSelectedApiName(item.apiName);
                    onClearResult();
                  }}
                  aria-current={active ? "true" : undefined}
                  className={`w-full rounded-xl px-3 py-2.5 text-left transition ${
                    active ? "bg-ink text-white shadow-sm" : "hover:bg-ink/5"
                  }`}
                >
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-sm font-semibold">
                      {item.displayName || item.apiName}
                    </span>
                    {isNew ? (
                      <Badge tone={active ? "dark" : "warning"}>new</Badge>
                    ) : null}
                    {issues.length > 0 ? (
                      <Badge tone={active ? "dark" : "warning"}>{issues.length}</Badge>
                    ) : null}
                  </span>
                  <span
                    className={`mt-0.5 block truncate font-mono text-[0.7rem] ${
                      active ? "text-white/50" : "text-ink/40"
                    }`}
                  >
                    {item.apiName}
                  </span>
                  <span
                    className={`mt-1 block truncate text-[0.7rem] ${
                      active ? "text-white/45" : "text-ink/40"
                    }`}
                  >
                    {item.from} → {item.to} · {CARDINALITY_LABELS[item.cardinality]}
                  </span>
                </button>
              );
            })}
          </nav>
        </section>

        <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
          <h3 className="text-sm font-semibold text-ink">T9b 关系类型表单</h3>
          <p className="mt-2">
            已覆盖 from/to、基数、外键与 many_to_many join 配置，以及新建/删除关系。
            侧栏会实时标记失效的 object/property 引用。
          </p>
          <p className="mt-3 border-t border-ink/10 pt-3">
            T9c 动作类型与 T9d 共享属性/接口已完成。复杂 projections 与 join 额外扩展保留原值。
          </p>
        </section>
      </aside>

      <div className="min-w-0">
        {selected ? (
          <LinkTypeForm
            linkType={selected}
            objectTypes={objectTypes}
            issues={selectedIssues}
            isNewLinkType={isNewLinkType}
            disabled={disabled}
            onChange={replaceSelected}
            onRename={renameSelected}
            onRemove={removeSelected}
          />
        ) : (
          <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
            <h2 className="text-lg font-semibold">没有关系类型</h2>
            <p className="mt-2 text-sm text-ink/55">
              {objectTypes.length === 0
                ? "请先在“对象类型”页签创建至少一个对象。"
                : "使用左侧“新建关系”按钮添加一个关系类型。"}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function defaultPropertyName(objectType: ObjectTypeDefinition): string {
  if (
    objectType.primaryKey &&
    objectType.properties.some((item) => item.apiName === objectType.primaryKey)
  ) {
    return objectType.primaryKey;
  }
  return objectType.properties[0]?.apiName ?? "";
}
