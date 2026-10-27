"use client";

import { useState } from "react";

import { InterfaceForm } from "@/components/ontology/designer/InterfaceForm";
import { Badge } from "@/components/ontology/ui";
import {
  clonePack,
  getInterfaces,
  getObjectTypes,
  getSharedPropertyTypes,
  interfaceReferenceIssues,
  uniquePropertyName,
  uniqueTypeName,
} from "@/lib/ontology-designer";
import type {
  InterfaceDefinition,
  InterfacePropertyDefinition,
  OntologyPack,
} from "@/lib/ontology-designer";

type InterfacePanelProps = {
  pack: OntologyPack;
  savedPack: OntologyPack;
  disabled: boolean;
  onPackChange: (pack: OntologyPack) => void;
  onClearResult: () => void;
};

export function InterfacePanel({
  pack,
  savedPack,
  disabled,
  onPackChange,
  onClearResult,
}: InterfacePanelProps) {
  const [selectedApiName, setSelectedApiName] = useState(
    getInterfaces(pack)[0]?.apiName ?? "",
  );

  const interfaces = getInterfaces(pack);
  const objectTypes = getObjectTypes(pack);
  const sharedPropertyTypes = getSharedPropertyTypes(pack);
  const savedInterfaces = getInterfaces(savedPack);
  const savedNames = new Set(savedInterfaces.map((item) => item.apiName));
  const activeApiName = interfaces.some((item) => item.apiName === selectedApiName)
    ? selectedApiName
    : (interfaces[0]?.apiName ?? "");
  const selected = interfaces.find((item) => item.apiName === activeApiName);
  const isNewInterface = selected ? !savedNames.has(selected.apiName) : false;
  const savedInterface = savedInterfaces.find(
    (item) => item.apiName === activeApiName,
  );
  const savedPropertyNames = new Set(
    savedInterface?.properties.map((property) => property.apiName) ?? [],
  );
  const selectedIssues = selected ? interfaceReferenceIssues(pack, selected) : [];
  const issueCount = interfaces.filter(
    (item) => interfaceReferenceIssues(pack, item).length > 0,
  ).length;
  const implementers = selected
    ? objectTypes
        .filter((item) => (item.interfaces ?? []).includes(selected.apiName))
        .map((item) => item.apiName)
    : [];

  function replaceSelected(next: InterfaceDefinition) {
    if (!selected) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    const current = getInterfaces(clone);
    const index = current.findIndex((item) => item.apiName === previousApiName);
    if (index < 0) {
      current.push(next);
    } else {
      current[index] = next;
    }
    clone.spec.interfaces = current;
    onPackChange(clone);
    onClearResult();
  }

  function renameSelected(nextApiName: string) {
    if (!selected || nextApiName === selected.apiName) {
      return;
    }
    if (interfaces.some((item) => item.apiName === nextApiName)) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    const current = getInterfaces(clone);
    const index = current.findIndex((item) => item.apiName === previousApiName);
    if (index >= 0) {
      current[index] = { ...current[index], apiName: nextApiName };
    }
    clone.spec.interfaces = current;
    clone.spec.objectTypes = getObjectTypes(clone).map((objectType) =>
      (objectType.interfaces ?? []).includes(previousApiName)
        ? {
            ...objectType,
            interfaces: (objectType.interfaces ?? []).map((name) =>
              name === previousApiName ? nextApiName : name,
            ),
          }
        : objectType,
    );
    onPackChange(clone);
    setSelectedApiName(nextApiName);
    onClearResult();
  }

  function addInterface() {
    const apiName = uniqueTypeName(
      "NewInterface",
      interfaces.map((item) => item.apiName),
    );
    const nextInterface: InterfaceDefinition = {
      apiName,
      displayName: "New interface",
      description: "",
      properties: [
        {
          apiName: "id",
          displayName: "ID",
          dataType: { type: "string" },
          required: true,
        },
      ],
    };
    const clone = clonePack(pack);
    clone.spec.interfaces = [...getInterfaces(clone), nextInterface];
    onPackChange(clone);
    setSelectedApiName(apiName);
    onClearResult();
  }

  function removeSelected() {
    if (!selected || savedNames.has(selected.apiName)) {
      return;
    }
    if (!window.confirm(`删除尚未保存的接口 ${selected.apiName}？对象类型中的引用会一并移除。`)) {
      return;
    }
    const removedApiName = selected.apiName;
    const clone = clonePack(pack);
    clone.spec.interfaces = getInterfaces(clone).filter(
      (item) => item.apiName !== removedApiName,
    );
    clone.spec.objectTypes = getObjectTypes(clone).map((objectType) =>
      (objectType.interfaces ?? []).includes(removedApiName)
        ? {
            ...objectType,
            interfaces: (objectType.interfaces ?? []).filter(
              (name) => name !== removedApiName,
            ),
          }
        : objectType,
    );
    onPackChange(clone);
    const remaining = interfaces.filter((item) => item.apiName !== removedApiName);
    setSelectedApiName(remaining[0]?.apiName ?? "");
    onClearResult();
  }

  function addProperty() {
    if (!selected) {
      return;
    }
    const apiName = uniquePropertyName(
      selected.properties.map((item) => item.apiName),
    );
    replaceSelected({
      ...selected,
      properties: [
        ...selected.properties,
        {
          apiName,
          displayName: "New interface property",
          dataType: { type: "string" },
          required: false,
        },
      ],
    });
  }

  function updateProperty(apiName: string, nextProperty: InterfacePropertyDefinition) {
    if (!selected) {
      return;
    }
    replaceSelected({
      ...selected,
      properties: selected.properties.map((item) =>
        item.apiName === apiName ? nextProperty : item,
      ),
    });
  }

  function renameProperty(oldApiName: string, nextApiName: string) {
    if (!selected || oldApiName === nextApiName) {
      return;
    }
    if (selected.properties.some((item) => item.apiName === nextApiName)) {
      return;
    }
    replaceSelected({
      ...selected,
      properties: selected.properties.map((item) =>
        item.apiName === oldApiName ? { ...item, apiName: nextApiName } : item,
      ),
    });
  }

  function removeProperty(apiName: string) {
    if (!selected || selected.properties.length <= 1) {
      return;
    }
    replaceSelected({
      ...selected,
      properties: selected.properties.filter((item) => item.apiName !== apiName),
    });
  }

  return (
    <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="space-y-4">
        <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <header className="flex items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">接口</h2>
              <p className="mt-0.5 text-xs text-ink/40">
                {interfaces.length} 个
                {issueCount > 0 ? ` · ${issueCount} 个检查问题` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={addInterface}
              disabled={disabled}
              className="rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              + 新建接口
            </button>
          </header>
          <nav aria-label="接口列表" className="max-h-[52rem] space-y-1 overflow-y-auto p-2">
            {interfaces.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs leading-5 text-ink/45">
                当前没有接口。可以新建一个接口，再定义对象类型需要实现的属性契约。
              </p>
            ) : null}
            {interfaces.map((item) => {
              const active = item.apiName === activeApiName;
              const isNew = !savedNames.has(item.apiName);
              const issues = interfaceReferenceIssues(pack, item);
              const count = objectTypes.filter((objectType) =>
                (objectType.interfaces ?? []).includes(item.apiName),
              ).length;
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
                    {item.properties.length} properties · {count} implementers
                  </span>
                </button>
              );
            })}
          </nav>
        </section>

        <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
          <h3 className="text-sm font-semibold text-ink">T9d 共享属性与接口表单</h3>
          <p className="mt-2">
            已覆盖共享属性数据类型、接口属性、对象类型接口引用和引用检查。接口至少保留一个属性。
          </p>
          <p className="mt-3 border-t border-ink/10 pt-3">
            已保存的共享属性/接口本表单不提供删除，避免破坏对象、动作和接口引用；可在 YAML
            编辑器中处理。保存仍使用 If-Match revision。
          </p>
        </section>
      </aside>

      <div className="min-w-0">
        {selected ? (
          <InterfaceForm
            interfaceType={selected}
            objectTypes={objectTypes}
            sharedPropertyTypes={sharedPropertyTypes}
            implementers={implementers}
            isNewInterface={isNewInterface}
            savedPropertyNames={savedPropertyNames}
            disabled={disabled}
            issues={selectedIssues}
            onChange={replaceSelected}
            onRename={renameSelected}
            onRemoveInterface={removeSelected}
            onAddProperty={addProperty}
            onRemoveProperty={removeProperty}
            onUpdateProperty={updateProperty}
            onRenameProperty={renameProperty}
          />
        ) : (
          <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
            <h2 className="text-lg font-semibold">没有接口</h2>
            <p className="mt-2 text-sm text-ink/55">
              使用左侧“新建接口”按钮添加一个接口。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
