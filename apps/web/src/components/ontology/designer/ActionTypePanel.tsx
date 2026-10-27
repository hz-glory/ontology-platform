"use client";

import { useState } from "react";

import { ActionTypeForm } from "@/components/ontology/designer/ActionTypeForm";
import { Badge } from "@/components/ontology/ui";
import {
  actionReferenceIssues,
  clonePack,
  getActionTypes,
  getLinkTypes,
  getObjectTypes,
  getSharedPropertyTypes,
  uniqueTypeName,
} from "@/lib/ontology-designer";
import type {
  ActionTypeDefinition,
  OntologyPack,
} from "@/lib/ontology-designer";

type ActionTypePanelProps = {
  pack: OntologyPack;
  savedPack: OntologyPack;
  disabled: boolean;
  onPackChange: (pack: OntologyPack) => void;
  onClearResult: () => void;
};

export function ActionTypePanel({
  pack,
  savedPack,
  disabled,
  onPackChange,
  onClearResult,
}: ActionTypePanelProps) {
  const [selectedApiName, setSelectedApiName] = useState(
    getActionTypes(pack)[0]?.apiName ?? "",
  );

  const actionTypes = getActionTypes(pack);
  const objectTypes = getObjectTypes(pack);
  const linkTypes = getLinkTypes(pack);
  const sharedPropertyTypes = getSharedPropertyTypes(pack);
  const savedNames = new Set(getActionTypes(savedPack).map((item) => item.apiName));
  const activeApiName = actionTypes.some((item) => item.apiName === selectedApiName)
    ? selectedApiName
    : (actionTypes[0]?.apiName ?? "");
  const selected = actionTypes.find((item) => item.apiName === activeApiName);
  const isNewActionType = selected ? !savedNames.has(selected.apiName) : false;
  const savedAction = getActionTypes(savedPack).find(
    (item) => item.apiName === activeApiName,
  );
  const savedParameterNames = new Set(
    savedAction?.parameters.map((parameter) => parameter.name) ?? [],
  );
  const selectedIssues = selected ? actionReferenceIssues(pack, selected) : [];
  const issueCount = actionTypes.filter(
    (item) => actionReferenceIssues(pack, item).length > 0,
  ).length;

  function replaceSelected(next: ActionTypeDefinition) {
    if (!selected) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    const current = getActionTypes(clone);
    const index = current.findIndex((item) => item.apiName === previousApiName);
    if (index < 0) {
      current.push(next);
    } else {
      current[index] = next;
    }
    clone.spec.actionTypes = current;
    onPackChange(clone);
    onClearResult();
  }

  function renameSelected(nextApiName: string) {
    if (!selected || nextApiName === selected.apiName) {
      return;
    }
    if (actionTypes.some((item) => item.apiName === nextApiName)) {
      return;
    }
    replaceSelected({ ...selected, apiName: nextApiName });
    setSelectedApiName(nextApiName);
  }

  function addActionType() {
    const apiName = uniqueTypeName(
      "NewAction",
      actionTypes.map((item) => item.apiName),
    );
    const targetObject = objectTypes[0];
    const nextAction: ActionTypeDefinition = {
      apiName,
      displayName: "New action",
      description: "",
      status: "active",
      parameters: targetObject
        ? [
            {
              name: "target",
              displayName: "Target",
              dataType: { type: "objectRef", objectType: targetObject.apiName },
              required: true,
            },
          ]
        : [],
      rules: targetObject
        ? [{ type: "modifyObject", object: "$target", assignments: { field: "" } }]
        : [{ type: "function", function: "functionName", inputs: {} }],
      permissions: {
        execute: { roles: [], groups: [], users: [] },
      },
    };
    const clone = clonePack(pack);
    clone.spec.actionTypes = [...getActionTypes(clone), nextAction];
    onPackChange(clone);
    setSelectedApiName(apiName);
    onClearResult();
  }

  function removeSelected() {
    if (!selected || savedNames.has(selected.apiName)) {
      return;
    }
    const removedApiName = selected.apiName;
    const clone = clonePack(pack);
    clone.spec.actionTypes = getActionTypes(clone).filter(
      (item) => item.apiName !== removedApiName,
    );
    onPackChange(clone);
    const remaining = actionTypes.filter((item) => item.apiName !== removedApiName);
    setSelectedApiName(remaining[0]?.apiName ?? "");
    onClearResult();
  }

  return (
    <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="space-y-4">
        <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <header className="flex items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">动作类型</h2>
              <p className="mt-0.5 text-xs text-ink/40">
                {actionTypes.length} 个
                {issueCount > 0 ? ` · ${issueCount} 个检查问题` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={addActionType}
              disabled={disabled}
              className="rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              + 新建动作
            </button>
          </header>
          <nav aria-label="动作类型列表" className="max-h-[52rem] space-y-1 overflow-y-auto p-2">
            {actionTypes.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs leading-5 text-ink/45">
                当前没有动作类型。可以新建一个动作，再配置参数与规则。
              </p>
            ) : null}
            {actionTypes.map((item) => {
              const active = item.apiName === activeApiName;
              const isNew = !savedNames.has(item.apiName);
              const issues = actionReferenceIssues(pack, item);
              const target = item.parameters.find(
                (parameter) =>
                  parameter.dataType?.type === "objectRef" ||
                  parameter.dataType?.type === "objectSet",
              );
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
                    {item.parameters.length} params · {item.rules.length} rules
                    {target?.dataType.objectType ? ` · ${target.dataType.objectType}` : ""}
                  </span>
                </button>
              );
            })}
          </nav>
        </section>

        <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
          <h3 className="text-sm font-semibold text-ink">T9c 动作类型表单</h3>
          <p className="mt-2">
            已覆盖参数、规则、提交条件、副作用、权限和治理。表单会实时检查对象/关系/共享属性引用以及规则表达式。
          </p>
          <p className="mt-3 border-t border-ink/10 pt-3">
            T9d 共享属性/接口已完成。execution、audit、projections 与复杂 options/default
            保留原值，可在 YAML 编辑器维护。
          </p>
        </section>
      </aside>

      <div className="min-w-0">
        {selected ? (
          <ActionTypeForm
            actionType={selected}
            objectTypes={objectTypes}
            linkTypes={linkTypes}
            sharedPropertyTypes={sharedPropertyTypes}
            actionNames={actionTypes
              .map((item) => item.apiName)
              .filter((name) => name !== selected.apiName)}
            isNewActionType={isNewActionType}
            savedParameterNames={savedParameterNames}
            disabled={disabled}
            issues={selectedIssues}
            onChange={replaceSelected}
            onRename={renameSelected}
            onRemove={removeSelected}
          />
        ) : (
          <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
            <h2 className="text-lg font-semibold">没有动作类型</h2>
            <p className="mt-2 text-sm text-ink/55">
              使用左侧“新建动作”按钮添加一个动作类型。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
