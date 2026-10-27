"use client";

import type {
  LinkCardinality,
  LinkTypeDefinition,
  ObjectTypeDefinition,
} from "@/lib/ontology-designer";
import {
  CARDINALITY_LABELS,
  LINK_CARDINALITIES,
  OBJECT_STATUSES,
} from "@/lib/ontology-designer";

import { Badge } from "@/components/ontology/ui";
import {
  Section,
  SelectField,
  TextAreaField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";

type LinkTypeFormProps = {
  linkType: LinkTypeDefinition;
  objectTypes: ObjectTypeDefinition[];
  issues: string[];
  isNewLinkType: boolean;
  disabled: boolean;
  onChange: (linkType: LinkTypeDefinition) => void;
  onRename: (apiName: string) => void;
  onRemove: () => void;
};

export function LinkTypeForm({
  linkType,
  objectTypes,
  issues,
  isNewLinkType,
  disabled,
  onChange,
  onRename,
  onRemove,
}: LinkTypeFormProps) {
  const fromObject = objectTypes.find((item) => item.apiName === linkType.from);
  const toObject = objectTypes.find((item) => item.apiName === linkType.to);
  const manyToMany = linkType.cardinality === "many_to_many";
  const fromProperties = fromObject?.properties ?? [];
  const toProperties = toObject?.properties ?? [];

  function update(patch: Partial<LinkTypeDefinition>) {
    onChange({ ...linkType, ...patch });
  }

  function updateFrom(nextFrom: string) {
    const nextObject = objectTypes.find((item) => item.apiName === nextFrom);
    const next = { ...linkType, from: nextFrom };
    if (manyToMany) {
      next.join = {
        dataset: linkType.join?.dataset || `dataset://${nextFrom}_${linkType.to}`.toLowerCase(),
        fromProperty: chooseProperty(nextObject, linkType.join?.fromProperty),
        toProperty: linkType.join?.toProperty ?? chooseProperty(toObject, undefined),
        ...(linkType.join?.fromColumn ? { fromColumn: linkType.join.fromColumn } : {}),
        ...(linkType.join?.toColumn ? { toColumn: linkType.join.toColumn } : {}),
      };
    } else {
      next.foreignKey = {
        fromProperty: chooseProperty(nextObject, linkType.foreignKey?.fromProperty),
        toProperty: linkType.foreignKey?.toProperty ?? chooseProperty(toObject, undefined),
      };
    }
    onChange(next);
  }

  function updateTo(nextTo: string) {
    const nextObject = objectTypes.find((item) => item.apiName === nextTo);
    const next = { ...linkType, to: nextTo };
    if (manyToMany) {
      next.join = {
        dataset: linkType.join?.dataset || `dataset://${linkType.from}_${nextTo}`.toLowerCase(),
        fromProperty: linkType.join?.fromProperty ?? chooseProperty(fromObject, undefined),
        toProperty: chooseProperty(nextObject, linkType.join?.toProperty),
        ...(linkType.join?.fromColumn ? { fromColumn: linkType.join.fromColumn } : {}),
        ...(linkType.join?.toColumn ? { toColumn: linkType.join.toColumn } : {}),
      };
    } else {
      next.foreignKey = {
        fromProperty: linkType.foreignKey?.fromProperty ?? chooseProperty(fromObject, undefined),
        toProperty: chooseProperty(nextObject, linkType.foreignKey?.toProperty),
      };
    }
    onChange(next);
  }

  function updateCardinality(nextCardinality: LinkCardinality) {
    const next = { ...linkType, cardinality: nextCardinality };
    if (nextCardinality === "many_to_many") {
      delete next.foreignKey;
      next.join = linkType.join ?? {
        dataset: `dataset://${linkType.from}_${linkType.to}`.toLowerCase(),
        fromProperty: chooseProperty(fromObject, undefined),
        toProperty: chooseProperty(toObject, undefined),
      };
    } else {
      delete next.join;
      next.foreignKey = linkType.foreignKey ?? {
        fromProperty: chooseProperty(fromObject, undefined),
        toProperty: chooseProperty(toObject, undefined),
      };
    }
    onChange(next);
  }

  function updateForeignKey(patch: { fromProperty?: string; toProperty?: string }) {
    update({
      foreignKey: {
        fromProperty: patch.fromProperty ?? linkType.foreignKey?.fromProperty ?? "",
        toProperty: patch.toProperty ?? linkType.foreignKey?.toProperty ?? "",
      },
    });
  }

  function updateJoin(patch: {
    dataset?: string;
    fromProperty?: string;
    toProperty?: string;
    fromColumn?: string;
    toColumn?: string;
  }) {
    update({
      join: {
        dataset: patch.dataset ?? linkType.join?.dataset ?? "",
        fromProperty: patch.fromProperty ?? linkType.join?.fromProperty ?? "",
        toProperty: patch.toProperty ?? linkType.join?.toProperty ?? "",
        ...(patch.fromColumn !== undefined
          ? patch.fromColumn === ""
            ? {}
            : { fromColumn: patch.fromColumn }
          : linkType.join?.fromColumn
            ? { fromColumn: linkType.join.fromColumn }
            : {}),
        ...(patch.toColumn !== undefined
          ? patch.toColumn === ""
            ? {}
            : { toColumn: patch.toColumn }
          : linkType.join?.toColumn
            ? { toColumn: linkType.join.toColumn }
            : {}),
      },
    });
  }

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Section
        title="关系类型"
        description="定义对象之间的有向关系。from/to 是对象类型；非多对多关系使用 foreignKey，多对多关系使用 join。"
        actions={
          <>
            <Badge tone="accent">{CARDINALITY_LABELS[linkType.cardinality]}</Badge>
            <button
              type="button"
              onClick={() => {
                if (window.confirm(`删除关系类型 ${linkType.apiName}？`)) {
                  onRemove();
                }
              }}
              className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
            >
              删除关系
            </button>
          </>
        }
      >
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="API name"
            value={linkType.apiName}
            onChange={onRename}
            readOnly={!isNewLinkType}
            mono
            pattern="^[A-Z][A-Za-z0-9]*$"
            hint={
              isNewLinkType
                ? "大写字母开头，例如 OrderSupplier。保存后不可在表单中改名。"
                : "已保存关系的 API name 只读。"
            }
          />
          <TextField
            label="Display name"
            value={linkType.displayName}
            onChange={(value) => update({ displayName: value })}
            placeholder="Supplier"
          />
          <SelectField
            label="Status"
            value={linkType.status}
            onChange={(value) => update({ status: value })}
            options={OBJECT_STATUSES.map((status) => ({ value: status, label: status }))}
          />
          <SelectField
            label="Cardinality"
            value={linkType.cardinality}
            onChange={(value) => updateCardinality(value as LinkCardinality)}
            options={LINK_CARDINALITIES.map((cardinality) => ({
              value: cardinality,
              label: `${cardinality} (${CARDINALITY_LABELS[cardinality]})`,
            }))}
          />
          <SelectField
            label="From object"
            value={linkType.from}
            onChange={updateFrom}
            options={objectTypes.map((item) => ({
              value: item.apiName,
              label: `${item.displayName || item.apiName} · ${item.apiName}`,
            }))}
            hint="关系的起点对象类型。"
          />
          <SelectField
            label="To object"
            value={linkType.to}
            onChange={updateTo}
            options={objectTypes.map((item) => ({
              value: item.apiName,
              label: `${item.displayName || item.apiName} · ${item.apiName}`,
            }))}
            hint="关系的终点对象类型。"
          />
          <TextAreaField
            label="Description"
            value={linkType.description ?? ""}
            onChange={(value) => update({ description: value })}
            placeholder="这个关系代表什么业务含义？"
            className="md:col-span-2"
          />
        </div>
      </Section>

      <Section
        title={manyToMany ? "Join 配置" : "外键配置"}
        description={
          manyToMany
            ? "多对多关系通过 join 数据集和两侧属性定义映射。"
            : "外键关系需要指定 from 对象上的属性和 to 对象上的属性。"
        }
        actions={<Badge tone={manyToMany ? "warning" : "neutral"}>{manyToMany ? "many_to_many" : "foreignKey"}</Badge>}
      >
        {manyToMany ? (
          <div className="grid gap-4 md:grid-cols-2">
            <TextField
              label="Dataset"
              value={linkType.join?.dataset ?? ""}
              onChange={(value) => updateJoin({ dataset: value })}
              placeholder="dataset://retail/sku_supplier"
              mono
              className="md:col-span-2"
            />
            <SelectField
              label="From property"
              value={linkType.join?.fromProperty ?? ""}
              onChange={(value) => updateJoin({ fromProperty: value })}
              options={fromProperties.map((property) => ({
                value: property.apiName,
                label: `${property.displayName || property.apiName} · ${property.apiName}`,
              }))}
              hint={`${linkType.from || "from"} 上的属性。`}
            />
            <SelectField
              label="To property"
              value={linkType.join?.toProperty ?? ""}
              onChange={(value) => updateJoin({ toProperty: value })}
              options={toProperties.map((property) => ({
                value: property.apiName,
                label: `${property.displayName || property.apiName} · ${property.apiName}`,
              }))}
              hint={`${linkType.to || "to"} 上的属性。`}
            />
            <TextField
              label="From column"
              value={linkType.join?.fromColumn ?? ""}
              onChange={(value) => updateJoin({ fromColumn: value })}
              placeholder="sku_id"
              hint="可选，数据集侧列名。"
            />
            <TextField
              label="To column"
              value={linkType.join?.toColumn ?? ""}
              onChange={(value) => updateJoin({ toColumn: value })}
              placeholder="supplier_id"
              hint="可选，数据集侧列名。"
            />
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            <SelectField
              label="From property"
              value={linkType.foreignKey?.fromProperty ?? ""}
              onChange={(value) => updateForeignKey({ fromProperty: value })}
              options={fromProperties.map((property) => ({
                value: property.apiName,
                label: `${property.displayName || property.apiName} · ${property.apiName}`,
              }))}
              hint={`${linkType.from || "from"} 上的外键属性。`}
            />
            <SelectField
              label="To property"
              value={linkType.foreignKey?.toProperty ?? ""}
              onChange={(value) => updateForeignKey({ toProperty: value })}
              options={toProperties.map((property) => ({
                value: property.apiName,
                label: `${property.displayName || property.apiName} · ${property.apiName}`,
              }))}
              hint={`${linkType.to || "to"} 上被引用的属性，通常是主键。`}
            />
          </div>
        )}
      </Section>

      {issues.length > 0 ? (
        <section className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <div className="flex items-center gap-2">
            <Badge tone="warning">引用检查</Badge>
            <span className="text-xs font-medium">{issues.length} 个问题</span>
          </div>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5">
            {issues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        </section>
      ) : (
        <p className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-900">
          引用检查通过：from/to 对象和属性引用都存在。
        </p>
      )}
    </fieldset>
  );
}

function chooseProperty(
  objectType: ObjectTypeDefinition | undefined,
  preferred: string | undefined,
): string {
  if (!objectType) {
    return preferred ?? "";
  }
  if (preferred && objectType.properties.some((item) => item.apiName === preferred)) {
    return preferred;
  }
  if (
    objectType.primaryKey &&
    objectType.properties.some((item) => item.apiName === objectType.primaryKey)
  ) {
    return objectType.primaryKey;
  }
  return objectType.properties[0]?.apiName ?? "";
}
