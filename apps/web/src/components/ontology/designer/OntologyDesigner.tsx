"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import Link from "next/link";
import { useEffect, useState } from "react";

import { ActionTypePanel } from "@/components/ontology/designer/ActionTypePanel";
import { InterfacePanel } from "@/components/ontology/designer/InterfacePanel";
import { LinkTypePanel } from "@/components/ontology/designer/LinkTypePanel";
import { ObjectTypeForm } from "@/components/ontology/designer/ObjectTypeForm";
import { SharedPropertyPanel } from "@/components/ontology/designer/SharedPropertyPanel";
import { ValidationPanel } from "@/components/ontology/editor/ValidationPanel";
import { Badge, InlineCode } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import {
  clonePack,
  getActionTypes,
  getInterfaces,
  getLinkTypes,
  getObjectTypes,
  getSharedPropertyTypes,
  uniquePropertyName,
  uniqueTypeName,
} from "@/lib/ontology-designer";
import type {
  DesignerIntent,
  ObjectPropertyDefinition,
  ObjectTypeDefinition,
  OntologyPack,
  PackActionResult,
} from "@/lib/ontology-designer";
import {
  publishPackAction,
  reloadPackAction,
  savePackAction,
} from "@/app/w/[tenant]/p/[project]/ontology/designer/actions";

type OntologyDesignerProps = {
  tenant: string;
  project: string;
  initialPack: OntologyPack;
  initialRevision: number;
  initialVersion: number;
  initialUpdatedAt: string;
  initialPublishedVersion: number | null;
};

export function OntologyDesigner({
  tenant,
  project,
  initialPack,
  initialRevision,
  initialVersion,
  initialUpdatedAt,
  initialPublishedVersion,
}: OntologyDesignerProps) {
  const timezone = useTimezone();
  const [pack, setPack] = useState(initialPack);
  const [savedPack, setSavedPack] = useState(initialPack);
  const [revision, setRevision] = useState(initialRevision);
  const [version, setVersion] = useState(initialVersion);
  const [updatedAt, setUpdatedAt] = useState(initialUpdatedAt);
  const [publishedVersion, setPublishedVersion] = useState<number | null>(
    initialPublishedVersion,
  );
  const [selectedApiName, setSelectedApiName] = useState(
    getObjectTypes(initialPack)[0]?.apiName ?? "",
  );
  const [resourceTab, setResourceTab] = useState<
    "objects" | "links" | "actions" | "shared" | "interfaces"
  >("objects");
  const [result, setResult] = useState<PackActionResult | null>(null);
  const [pendingIntent, setPendingIntent] = useState<DesignerIntent | null>(null);
  const [draftMissing, setDraftMissing] = useState(false);

  const objectTypes = getObjectTypes(pack);
  const linkTypes = getLinkTypes(pack);
  const actionTypes = getActionTypes(pack);
  const interfaces = getInterfaces(pack);
  const savedObjectTypes = getObjectTypes(savedPack);
  const sharedPropertyTypes = getSharedPropertyTypes(pack);
  const activeApiName = objectTypes.some((item) => item.apiName === selectedApiName)
    ? selectedApiName
    : (objectTypes[0]?.apiName ?? "");
  const selected = objectTypes.find((item) => item.apiName === activeApiName);
  const savedSelected = savedObjectTypes.find((item) => item.apiName === activeApiName);
  const savedObjectNames = new Set(savedObjectTypes.map((item) => item.apiName));
  const savedPropertyNames = new Set(
    savedSelected?.properties.map((item) => item.apiName) ?? [],
  );
  const isNewObjectType = selected ? !savedObjectNames.has(selected.apiName) : false;
  const dirty = pack !== savedPack;
  const pending = pendingIntent !== null;

  useEffect(() => {
    if (!dirty) {
      return;
    }
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [dirty]);

  function updateSelected(next: ObjectTypeDefinition) {
    if (!selected) {
      return;
    }
    const previousApiName = selected.apiName;
    setPack((current) => {
      const clone = clonePack(current);
      const types = getObjectTypes(clone);
      const index = types.findIndex((item) => item.apiName === previousApiName);
      if (index < 0) {
        types.push(next);
      } else {
        types[index] = next;
      }
      clone.spec.objectTypes = types;
      return clone;
    });
    setResult(null);
  }

  function renameSelectedObject(nextApiName: string) {
    if (!selected || nextApiName === selected.apiName) {
      return;
    }
    if (objectTypes.some((item) => item.apiName === nextApiName)) {
      return;
    }
    const previousApiName = selected.apiName;
    setPack((current) => {
      const clone = clonePack(current);
      const types = getObjectTypes(clone);
      const index = types.findIndex((item) => item.apiName === previousApiName);
      if (index >= 0) {
        types[index] = { ...types[index], apiName: nextApiName };
      }
      clone.spec.objectTypes = types;
      return clone;
    });
    setSelectedApiName(nextApiName);
    setResult(null);
  }

  function updateProperty(apiName: string, nextProperty: ObjectPropertyDefinition) {
    if (!selected) {
      return;
    }
    updateSelected({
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
    updateSelected({
      ...selected,
      primaryKey: selected.primaryKey === oldApiName ? nextApiName : selected.primaryKey,
      titleKey: selected.titleKey === oldApiName ? nextApiName : selected.titleKey,
      properties: selected.properties.map((item) =>
        item.apiName === oldApiName ? { ...item, apiName: nextApiName } : item,
      ),
    });
  }

  function addProperty() {
    if (!selected) {
      return;
    }
    const apiName = uniquePropertyName(selected.properties.map((item) => item.apiName));
    updateSelected({
      ...selected,
      properties: [
        ...selected.properties,
        {
          apiName,
          displayName: "New property",
          dataType: { type: "string" },
          required: false,
          unique: false,
          sensitive: false,
        },
      ],
    });
  }

  function removeProperty(apiName: string) {
    if (!selected || selected.properties.length <= 1) {
      return;
    }
    const remaining = selected.properties.filter((item) => item.apiName !== apiName);
    const fallbackKey = remaining[0]?.apiName ?? "";
    updateSelected({
      ...selected,
      primaryKey: selected.primaryKey === apiName ? fallbackKey : selected.primaryKey,
      titleKey: selected.titleKey === apiName ? fallbackKey : selected.titleKey,
      properties: remaining,
    });
  }

  function removeNewObjectType() {
    if (!selected || savedObjectNames.has(selected.apiName)) {
      return;
    }
    if (!window.confirm(`删除尚未保存的对象类型 ${selected.apiName}？`)) {
      return;
    }
    const removedApiName = selected.apiName;
    setPack((current) => {
      const clone = clonePack(current);
      clone.spec.objectTypes = getObjectTypes(clone).filter(
        (item) => item.apiName !== removedApiName,
      );
      return clone;
    });
    const remainingNames = objectTypes
      .filter((item) => item.apiName !== removedApiName)
      .map((item) => item.apiName);
    setSelectedApiName(remainingNames[0] ?? "");
    setResult(null);
  }

  function addObjectType() {
    const apiName = uniqueTypeName(
      "NewObjectType",
      objectTypes.map((item) => item.apiName),
    );
    const nextObject: ObjectTypeDefinition = {
      apiName,
      displayName: "New object type",
      pluralDisplayName: "New object types",
      description: "",
      status: "active",
      primaryKey: "id",
      titleKey: "id",
      properties: [
        {
          apiName: "id",
          displayName: "ID",
          dataType: { type: "string" },
          required: true,
          unique: true,
        },
      ],
    };
    setPack((current) => {
      const clone = clonePack(current);
      const types = getObjectTypes(clone);
      clone.spec.objectTypes = [...types, nextObject];
      return clone;
    });
    setSelectedApiName(apiName);
    setResult(null);
  }

  function applyResult(next: PackActionResult, snapshot?: OntologyPack) {
    setResult(next);
    if (next.revision !== undefined) {
      setRevision(next.revision);
    }
    if (next.version !== undefined) {
      setVersion(next.version);
    }
    if (next.updatedAt !== undefined) {
      setUpdatedAt(next.updatedAt);
    }
    if (next.publishedVersion !== undefined) {
      setPublishedVersion(next.publishedVersion);
    }
    if (next.pack) {
      const nextPack = next.pack as OntologyPack;
      setPack(nextPack);
      setSavedPack(nextPack);
      setDraftMissing(false);
      const names = getObjectTypes(nextPack).map((item) => item.apiName);
      if (!names.includes(selectedApiName)) {
        setSelectedApiName(names[0] ?? "");
      }
    } else if (next.saved && snapshot) {
      setSavedPack(snapshot);
    }
    if (next.emptyDraft) {
      setDraftMissing(true);
    }
  }

  async function runAction(intent: DesignerIntent, task: () => Promise<PackActionResult>) {
    if (pending) {
      return;
    }
    setPendingIntent(intent);
    setResult(null);
    try {
      const next = await task();
      applyResult(next);
    } catch (error) {
      setResult({
        ok: false,
        intent,
        code: "ACTION_FAILED",
        message: error instanceof Error ? error.message : "操作失败，请重试。",
      });
    } finally {
      setPendingIntent(null);
    }
  }

  async function save() {
    if (!dirty) {
      return;
    }
    const snapshot = pack;
    setPendingIntent("save");
    setResult(null);
    try {
      const next = await savePackAction({
        tenant,
        project,
        revision,
        pack: snapshot as Record<string, unknown>,
      });
      applyResult(next, snapshot);
    } catch (error) {
      setResult({
        ok: false,
        intent: "save",
        code: "ACTION_FAILED",
        message: error instanceof Error ? error.message : "保存失败，请重试。",
      });
    } finally {
      setPendingIntent(null);
    }
  }

  async function publish() {
    const snapshot = pack;
    setPendingIntent("publish");
    setResult(null);
    try {
      const next = await publishPackAction({
        tenant,
        project,
        revision,
        pack: snapshot as Record<string, unknown>,
      });
      applyResult(next, snapshot);
    } catch (error) {
      setResult({
        ok: false,
        intent: "publish",
        code: "ACTION_FAILED",
        message: error instanceof Error ? error.message : "发布失败，请重试。",
      });
    } finally {
      setPendingIntent(null);
    }
  }

  function reload() {
    if (dirty) {
      const confirmed = window.confirm("重新加载会丢失未保存的表单修改，继续？");
      if (!confirmed) {
        return;
      }
    }
    void runAction("reload", () => reloadPackAction({ tenant, project }));
  }

  function reset() {
    if (!dirty) {
      return;
    }
    setPack(savedPack);
    setResult({
      ok: true,
      intent: "save",
      message: "已重置未保存的表单修改。",
    });
    if (!getObjectTypes(savedPack).some((item) => item.apiName === selectedApiName)) {
      setSelectedApiName(getObjectTypes(savedPack)[0]?.apiName ?? "");
    }
  }

  if (draftMissing) {
    return (
      <div className="space-y-4">
        {result ? <DesignerNotice result={result} onReload={reload} pending={pending} /> : null}
        <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
          <h2 className="text-lg font-semibold">当前没有可用 draft</h2>
          <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-ink/55">
            草稿已被删除，或无法从 API 读取。请先修复 draft / published 数据，再重新加载设计器。
          </p>
          <button
            type="button"
            onClick={reload}
            disabled={pending}
            className="mt-5 rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
          >
            重新加载
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-ink/10 bg-white px-4 py-3 shadow-sm">
        <Badge tone="accent">draft v{version}</Badge>
        <Badge>revision {revision}</Badge>
        <Badge tone={publishedVersion === null ? "warning" : "success"}>
          {publishedVersion === null ? "no published" : `published v${publishedVersion}`}
        </Badge>
        <Badge tone={dirty ? "warning" : "success"}>{dirty ? "未保存" : "已同步"}</Badge>
        <span className="hidden text-xs text-ink/40 lg:inline">
          最近保存 {formatDateTime(updatedAt, timezone)}
        </span>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void save()}
            disabled={pending || !dirty}
            className="rounded-lg bg-accent px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "save" ? "保存中…" : "保存"}
          </button>
          <button
            type="button"
            onClick={() => void publish()}
            disabled={pending}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pendingIntent === "publish" ? "发布中…" : "保存并发布"}
          </button>
          <button
            type="button"
            onClick={reset}
            disabled={pending || !dirty}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5 disabled:cursor-not-allowed disabled:opacity-50"
          >
            重置修改
          </button>
          <button
            type="button"
            onClick={reload}
            disabled={pending}
            className="rounded-lg px-2 py-2 text-xs font-semibold text-ink/45 hover:text-ink disabled:opacity-50"
          >
            {pendingIntent === "reload" ? "加载中…" : "重新加载"}
          </button>
          <Link
            href={`/w/${tenant}/p/${project}/ontology/editor`}
            className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5"
          >
            YAML 编辑器
          </Link>
        </div>
      </div>

      {result ? <DesignerNotice result={result} onReload={reload} pending={pending} /> : null}
      {result?.validation ? <ValidationPanel validation={result.validation} /> : null}

      <div className="flex flex-wrap items-center gap-1.5 rounded-2xl border border-ink/10 bg-white p-1.5 shadow-sm">
        <button
          type="button"
          onClick={() => {
            setResourceTab("objects");
            setResult(null);
          }}
          disabled={pending}
          aria-pressed={resourceTab === "objects"}
          className={`rounded-xl px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
            resourceTab === "objects" ? "bg-ink text-white shadow-sm" : "text-ink/60 hover:bg-ink/5"
          }`}
        >
          对象类型
          <span
            className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[0.65rem] ${
              resourceTab === "objects" ? "bg-white/15 text-white" : "bg-ink/5 text-ink/45"
            }`}
          >
            {objectTypes.length}
          </span>
        </button>
        <button
          type="button"
          onClick={() => {
            setResourceTab("links");
            setResult(null);
          }}
          disabled={pending}
          aria-pressed={resourceTab === "links"}
          className={`rounded-xl px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
            resourceTab === "links" ? "bg-ink text-white shadow-sm" : "text-ink/60 hover:bg-ink/5"
          }`}
        >
          关系类型
          <span
            className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[0.65rem] ${
              resourceTab === "links" ? "bg-white/15 text-white" : "bg-ink/5 text-ink/45"
            }`}
          >
            {linkTypes.length}
          </span>
        </button>
        <button
          type="button"
          onClick={() => {
            setResourceTab("actions");
            setResult(null);
          }}
          disabled={pending}
          aria-pressed={resourceTab === "actions"}
          className={`rounded-xl px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
            resourceTab === "actions" ? "bg-ink text-white shadow-sm" : "text-ink/60 hover:bg-ink/5"
          }`}
        >
          动作类型
          <span
            className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[0.65rem] ${
              resourceTab === "actions" ? "bg-white/15 text-white" : "bg-ink/5 text-ink/45"
            }`}
          >
            {actionTypes.length}
          </span>
        </button>
        <button
          type="button"
          onClick={() => {
            setResourceTab("shared");
            setResult(null);
          }}
          disabled={pending}
          aria-pressed={resourceTab === "shared"}
          className={`rounded-xl px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
            resourceTab === "shared" ? "bg-ink text-white shadow-sm" : "text-ink/60 hover:bg-ink/5"
          }`}
        >
          共享属性
          <span
            className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[0.65rem] ${
              resourceTab === "shared" ? "bg-white/15 text-white" : "bg-ink/5 text-ink/45"
            }`}
          >
            {sharedPropertyTypes.length}
          </span>
        </button>
        <button
          type="button"
          onClick={() => {
            setResourceTab("interfaces");
            setResult(null);
          }}
          disabled={pending}
          aria-pressed={resourceTab === "interfaces"}
          className={`rounded-xl px-3 py-2 text-xs font-semibold transition disabled:opacity-50 ${
            resourceTab === "interfaces"
              ? "bg-ink text-white shadow-sm"
              : "text-ink/60 hover:bg-ink/5"
          }`}
        >
          接口
          <span
            className={`ml-1.5 rounded-full px-1.5 py-0.5 text-[0.65rem] ${
              resourceTab === "interfaces" ? "bg-white/15 text-white" : "bg-ink/5 text-ink/45"
            }`}
          >
            {interfaces.length}
          </span>
        </button>
        <span className="ml-1 hidden text-xs text-ink/35 md:inline">
          T9 表单设计器已完成
        </span>
      </div>

      {resourceTab === "objects" ? (
        <div className="grid gap-5 xl:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="space-y-4">
          <section className="overflow-hidden rounded-2xl border border-ink/10 bg-white shadow-sm">
            <header className="flex items-center justify-between gap-2 border-b border-ink/10 px-4 py-3">
              <div>
                <h2 className="text-sm font-semibold">对象类型</h2>
                <p className="mt-0.5 text-xs text-ink/40">{objectTypes.length} 个</p>
              </div>
              <button
                type="button"
                onClick={addObjectType}
                disabled={pending}
                className="rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white disabled:opacity-50"
              >
                + 新建
              </button>
            </header>
            <nav aria-label="对象类型列表" className="max-h-[52rem] space-y-1 overflow-y-auto p-2">
              {objectTypes.map((item) => {
                const active = item.apiName === activeApiName;
                const isNew = !savedObjectNames.has(item.apiName);
                return (
                  <button
                    key={item.apiName}
                    type="button"
                    onClick={() => {
                      setSelectedApiName(item.apiName);
                      setResult(null);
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
                    </span>
                    <span
                      className={`mt-0.5 block truncate font-mono text-[0.7rem] ${
                        active ? "text-white/50" : "text-ink/40"
                      }`}
                    >
                      {item.apiName}
                    </span>
                    <span
                      className={`mt-1 block text-[0.7rem] ${
                        active ? "text-white/45" : "text-ink/40"
                      }`}
                    >
                      {item.properties.length} properties · PK {item.primaryKey || "—"}
                    </span>
                  </button>
                );
              })}
            </nav>
          </section>

          <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-4 text-xs leading-6 text-ink/55">
            <h3 className="text-sm font-semibold text-ink">T9a 对象类型表单</h3>
            <p className="mt-2">
              当前覆盖对象类型基本信息、属性、主键和标题键。复杂 default、validation、projections
              与嵌套 array/struct 字段保留原值，可在 YAML 编辑器继续维护。
            </p>
            <p className="mt-3 border-t border-ink/10 pt-3">
              T9b 关系、T9c 动作、T9d 共享属性/接口已完成。对象类型可以勾选接口；表单保存仍使用 If-Match revision。
            </p>
          </section>
        </aside>

        <div className="min-w-0">
          {selected ? (
            <ObjectTypeForm
              objectType={selected}
              objectTypes={objectTypes}
              interfaceTypes={interfaces}
              sharedPropertyTypes={sharedPropertyTypes}
              isNewObjectType={isNewObjectType}
              savedPropertyNames={savedPropertyNames}
              disabled={pending}
              onChange={updateSelected}
              onRename={renameSelectedObject}
              onRemoveObjectType={removeNewObjectType}
              onAddProperty={addProperty}
              onRemoveProperty={removeProperty}
              onUpdateProperty={updateProperty}
              onRenameProperty={renameProperty}
            />
          ) : (
            <div className="rounded-2xl border border-dashed border-ink/15 bg-white/60 px-6 py-12 text-center">
              <h2 className="text-lg font-semibold">没有对象类型</h2>
              <p className="mt-2 text-sm text-ink/55">使用左侧“新建”按钮添加一个对象类型。</p>
            </div>
          )}
        </div>
        </div>
      ) : resourceTab === "links" ? (
        <LinkTypePanel
          pack={pack}
          savedPack={savedPack}
          disabled={pending}
          onPackChange={setPack}
          onClearResult={() => setResult(null)}
        />
      ) : resourceTab === "actions" ? (
        <ActionTypePanel
          pack={pack}
          savedPack={savedPack}
          disabled={pending}
          onPackChange={setPack}
          onClearResult={() => setResult(null)}
        />
      ) : resourceTab === "shared" ? (
        <SharedPropertyPanel
          pack={pack}
          savedPack={savedPack}
          disabled={pending}
          onPackChange={setPack}
          onClearResult={() => setResult(null)}
        />
      ) : (
        <InterfacePanel
          pack={pack}
          savedPack={savedPack}
          disabled={pending}
          onPackChange={setPack}
          onClearResult={() => setResult(null)}
        />
      )}
    </div>
  );
}

function DesignerNotice({
  result,
  onReload,
  pending,
}: {
  result: PackActionResult;
  onReload: () => void;
  pending: boolean;
}) {
  const warning = result.ok && result.validation !== undefined && !result.validation.ok;
  const tone = result.conflict || warning ? "warning" : result.ok ? "success" : "danger";
  const styles =
    tone === "success"
      ? "border-emerald-200 bg-emerald-50 text-emerald-900"
      : tone === "warning"
        ? "border-amber-200 bg-amber-50 text-amber-900"
        : "border-rose-200 bg-rose-50 text-rose-900";
  const badgeTone = tone === "success" ? "success" : tone === "warning" ? "warning" : "danger";

  return (
    <section
      aria-live="polite"
      className={`rounded-2xl border px-4 py-3 text-sm shadow-sm ${styles}`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={badgeTone}>{result.ok ? "OK" : "ERROR"}</Badge>
        {result.code ? (
          <span className="font-mono text-[0.72rem] opacity-70">{result.code}</span>
        ) : null}
        {result.requestId ? (
          <span className="ml-auto max-w-full truncate font-mono text-[0.68rem] opacity-45">
            request {result.requestId}
          </span>
        ) : null}
      </div>
      <p className="mt-2 leading-6">{result.message}</p>
      {result.conflict ? (
        <button
          type="button"
          onClick={onReload}
          disabled={pending}
          className="mt-3 rounded-lg bg-amber-900 px-3 py-2 text-xs font-semibold text-white disabled:opacity-50"
        >
          重新加载最新 draft
        </button>
      ) : null}
    </section>
  );
}