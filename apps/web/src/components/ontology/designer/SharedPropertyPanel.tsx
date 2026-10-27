"use client";

import { useState } from "react";

import { SharedPropertyForm } from "@/components/ontology/designer/SharedPropertyForm";
import { Badge } from "@/components/ontology/ui";
import {
  clonePack,
  getActionTypes,
  getInterfaces,
  getObjectTypes,
  getSharedPropertyTypes,
  sharedPropertyReferenceIssues,
  uniqueTypeName,
} from "@/lib/ontology-designer";
import type {
  DataTypeDefinition,
  OntologyPack,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";

type SharedPropertyPanelProps = {
  pack: OntologyPack;
  savedPack: OntologyPack;
  disabled: boolean;
  onPackChange: (pack: OntologyPack) => void;
  onClearResult: () => void;
};

export function SharedPropertyPanel({
  pack,
  savedPack,
  disabled,
  onPackChange,
  onClearResult,
}: SharedPropertyPanelProps) {
  const [selectedApiName, setSelectedApiName] = useState(
    getSharedPropertyTypes(pack)[0]?.apiName ?? "",
  );

  const sharedPropertyTypes = getSharedPropertyTypes(pack);
  const objectTypes = getObjectTypes(pack);
  const savedNames = new Set(
    getSharedPropertyTypes(savedPack).map((item) => item.apiName),
  );
  const activeApiName = sharedPropertyTypes.some(
    (item) => item.apiName === selectedApiName,
  )
    ? selectedApiName
    : (sharedPropertyTypes[0]?.apiName ?? "");
  const selected = sharedPropertyTypes.find(
    (item) => item.apiName === activeApiName,
  );
  const isNewSharedProperty = selected
    ? !savedNames.has(selected.apiName)
    : false;
  const selectedIssues = selected
    ? sharedPropertyReferenceIssues(pack, selected)
    : [];
  const issueCount = sharedPropertyTypes.filter(
    (item) => sharedPropertyReferenceIssues(pack, item).length > 0,
  ).length;

  function replaceSelected(next: SharedPropertyTypeDefinition) {
    if (!selected) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    const current = getSharedPropertyTypes(clone);
    const index = current.findIndex((item) => item.apiName === previousApiName);
    if (index < 0) {
      current.push(next);
    } else {
      current[index] = next;
    }
    clone.spec.sharedPropertyTypes = current;
    onPackChange(clone);
    onClearResult();
  }

  function renameSelected(nextApiName: string) {
    if (!selected || nextApiName === selected.apiName) {
      return;
    }
    if (sharedPropertyTypes.some((item) => item.apiName === nextApiName)) {
      return;
    }
    const previousApiName = selected.apiName;
    const clone = clonePack(pack);
    clone.spec.sharedPropertyTypes = getSharedPropertyTypes(clone).map((item) => ({
      ...item,
      apiName: item.apiName === previousApiName ? nextApiName : item.apiName,
      dataType: renameSharedDataType(
        item.dataType,
        previousApiName,
        nextApiName,
      ),
    }));
    clone.spec.objectTypes = getObjectTypes(clone).map((objectType) => ({
      ...objectType,
      properties: objectType.properties.map((property) => ({
        ...property,
        dataType: renameSharedDataType(
          property.dataType,
          previousApiName,
          nextApiName,
        ),
      })),
    }));
    clone.spec.interfaces = getInterfaces(clone).map((interfaceType) => ({
      ...interfaceType,
      properties: interfaceType.properties.map((property) => ({
        ...property,
        dataType: renameSharedDataType(
          property.dataType,
          previousApiName,
          nextApiName,
        ),
      })),
    }));
    clone.spec.actionTypes = getActionTypes(clone).map((actionType) => ({
      ...actionType,
      parameters: actionType.parameters.map((parameter) => ({
        ...parameter,
        dataType: renameSharedDataType(
          parameter.dataType,
          previousApiName,
          nextApiName,
        ),
      })),
    }));
    onPackChange(clone);
    setSelectedApiName(nextApiName);
    onClearResult();
  }

  function addSharedProperty() {
    const apiName = uniqueTypeName(
      "NewSharedProperty",
      sharedPropertyTypes.map((item) => item.apiName),
    );
    const nextSharedProperty: SharedPropertyTypeDefinition = {
      apiName,
      displayName: "New shared property",
      description: "",
      dataType: { type: "string" },
    };
    const clone = clonePack(pack);
    clone.spec.sharedPropertyTypes = [
      ...getSharedPropertyTypes(clone),
      nextSharedProperty,
    ];
    onPackChange(clone);
    setSelectedApiName(apiName);
    onClearResult();
  }

  function removeSelected() {
    if (!selected || savedNames.has(selected.apiName)) {
      return;
    }
    if (
      !window.confirm(
        `删除尚未保存的共享属性 ${selected.apiName}？所有引用会重置为 string。`,
      )
    ) {
      return;
    }
    const removedApiName = selected.apiName;
    const clone = clonePack(pack);
    clone.spec.sharedPropertyTypes = getSharedPropertyTypes(clone)
      .filter((item) => item.apiName !== removedApiName)
      .map((item) => ({
        ...item,
        dataType: resetSharedDataType(item.dataType, removedApiName),
      }));
    clone.spec.objectTypes = getObjectTypes(clone).map((objectType) => ({
      ...objectType,
      properties: objectType.properties.map((property) => ({
        ...property,
        dataType: resetSharedDataType(property.dataType, removedApiName),
      })),
    }));
    clone.spec.interfaces = getInterfaces(clone).map((interfaceType) => ({
      ...interfaceType,
      properties: interfaceType.properties.map((property) => ({
        ...property,
        dataType: resetSharedDataType(property.dataType, removedApiName),
      })),
    }));
    clone.spec.actionTypes = getActionTypes(clone).map((actionType) => ({
      ...actionType,
      parameters: actionType.parameters.map((parameter) => ({
        ...parameter,
        dataType: resetSharedDataType(parameter.dataType, removedApiName),
      })),
    }));
    onPackChange(clone);
    const remaining = sharedPropertyTypes.filter(
      (item) => item.apiName !== removedApiName,
    );
    setSelectedApiName(remaining[0]?.apiName ?? "");
    onClearResult();
  }

  return (
    <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
      <aside className="space-y-4">
        <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
          <header className="flex items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
            <div>
              <h2 className="text-sm font-semibold">共享属性</h2>
              <p className="mt-0.5 text-xs text-ink/40">
                {sharedPropertyTypes.length} 个
                {issueCount > 0 ? ` · ${issueCount} 个检查问题` : ""}
              </p>
            </div>
            <button
              type="button"
              onClick={addSharedProperty}
              disabled={disabled}
              className="rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-40"
            >
              + 新建共享属性
            </button>
          </header>
          <nav
            aria-label="共享属性列表"
            className="max-h-[52rem] space-y-1 overflow-y-auto p-2"
          >
            {sharedPropertyTypes.length === 0 ? (
              <p className="px-3 py-6 text-center text-xs leading-5 text-ink/45">
                当前没有共享属性。可以新建一个可复用的数据类型。
              </p>
            ) : null}
            {sharedPropertyTypes.map((item) => {
              const active = item.apiName === activeApiName;
              const isNew = !savedNames.has(item.apiName);
              const issues = sharedPropertyReferenceIssues(pack, item);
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
                    {item.dataType?.type ?? "—"} · shared type
                  </span>
                </button>
              );
            })}
          </nav>
        </section>

        <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
          <h3 className="text-sm font-semibold text-ink">T9d 共享属性表单</h3>
          <p className="mt-2">
            共享属性可被对象属性、动作参数和接口属性通过 dataType.shared 引用。新建共享属性的改名/删除会同步更新未保存引用。
          </p>
          <p className="mt-3 border-t border-ink/10 pt-3">
            已保存共享属性不提供删除，避免破坏引用；复杂 struct/array 嵌套请在 YAML 编辑器中维护。
          </p>
        </section>
      </aside>

      <div className="min-w-0">
        {selected ? (
          <SharedPropertyForm
            sharedPropertyType={selected}
            objectTypes={objectTypes}
            sharedPropertyTypes={sharedPropertyTypes}
            isNewSharedProperty={isNewSharedProperty}
            disabled={disabled}
            issues={selectedIssues}
            onChange={replaceSelected}
            onRename={renameSelected}
            onRemove={removeSelected}
          />
        ) : (
          <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
            <h2 className="text-lg font-semibold">没有共享属性</h2>
            <p className="mt-2 text-sm text-ink/55">
              使用左侧“新建共享属性”按钮添加一个共享类型。
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

function renameSharedDataType(
  dataType: DataTypeDefinition,
  previousApiName: string,
  nextApiName: string,
): DataTypeDefinition {
  const next: DataTypeDefinition = { ...dataType };
  if (
    next.type === "shared" &&
    next.sharedPropertyType === previousApiName
  ) {
    next.sharedPropertyType = nextApiName;
  }
  if (next.itemType) {
    next.itemType = renameSharedDataType(
      next.itemType,
      previousApiName,
      nextApiName,
    );
  }
  if (next.fields) {
    next.fields = Object.fromEntries(
      Object.entries(next.fields).map(([name, fieldType]) => [
        name,
        renameSharedDataType(fieldType, previousApiName, nextApiName),
      ]),
    );
  }
  return next;
}

function resetSharedDataType(
  dataType: DataTypeDefinition,
  removedApiName: string,
): DataTypeDefinition {
  if (
    dataType.type === "shared" &&
    dataType.sharedPropertyType === removedApiName
  ) {
    return { type: "string" };
  }
  const next: DataTypeDefinition = { ...dataType };
  if (next.itemType) {
    next.itemType = resetSharedDataType(next.itemType, removedApiName);
  }
  if (next.fields) {
    next.fields = Object.fromEntries(
      Object.entries(next.fields).map(([name, fieldType]) => [
        name,
        resetSharedDataType(fieldType, removedApiName),
      ]),
    );
  }
  return next;
}
