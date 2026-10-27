"use client";

import type {
  DataTypeDefinition,
  ObjectTypeDefinition,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";
import { DATA_TYPE_OPTIONS } from "@/lib/ontology-designer";

import {
  SelectField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";

type DataTypeFieldsProps = {
  dataType: DataTypeDefinition;
  objectTypes: ObjectTypeDefinition[];
  sharedPropertyTypes: SharedPropertyTypeDefinition[];
  onChange: (dataType: DataTypeDefinition) => void;
};

export function DataTypeFields({
  dataType,
  objectTypes,
  sharedPropertyTypes,
  onChange,
}: DataTypeFieldsProps) {
  function update(patch: Partial<DataTypeDefinition>) {
    onChange({ ...dataType, ...patch });
  }

  return (
    <>
      <SelectField
        label="Data type"
        value={dataType.type}
        onChange={(type) =>
          onChange(
            nextDataTypeDefinition(
              dataType,
              type,
              objectTypes,
              sharedPropertyTypes,
            ),
          )
        }
        options={DATA_TYPE_OPTIONS.map((type) => ({ value: type, label: type }))}
      />
      {dataType.type === "objectRef" || dataType.type === "objectSet" ? (
        <SelectField
          label="Object type"
          value={dataType.objectType ?? ""}
          onChange={(value) => update({ objectType: value })}
          options={
            objectTypes.length > 0
              ? objectTypes.map((candidate) => ({
                  value: candidate.apiName,
                  label: candidate.apiName,
                }))
              : [{ value: "", label: "没有可用对象类型" }]
          }
        />
      ) : null}
      {dataType.type === "shared" ? (
        <SelectField
          label="Shared property"
          value={dataType.sharedPropertyType ?? ""}
          onChange={(value) => update({ sharedPropertyType: value })}
          options={
            sharedPropertyTypes.length > 0
              ? sharedPropertyTypes.map((candidate) => ({
                  value: candidate.apiName,
                  label: candidate.apiName,
                }))
              : [{ value: "", label: "没有可用共享属性" }]
          }
        />
      ) : null}
      {dataType.type === "enum" ? (
        <TextField
          label="Enum values"
          value={(dataType.values ?? []).join(", ")}
          onChange={(value) =>
            update({
              values: [
                ...new Set(
                  value
                    .split(",")
                    .map((entry) => entry.trim())
                    .filter(Boolean),
                ),
              ],
            })
          }
          hint="逗号分隔，例如 draft, approved, rejected。"
        />
      ) : null}
      {dataType.type === "array" || dataType.type === "struct" ? (
        <p className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900 md:col-span-2">
          当前是 {dataType.type} 类型。嵌套 itemType/fields 会原样保留；修改嵌套结构请使用 YAML 编辑器。
        </p>
      ) : null}
    </>
  );
}

export function nextDataTypeDefinition(
  current: DataTypeDefinition,
  type: string,
  objectTypes: ObjectTypeDefinition[],
  sharedPropertyTypes: SharedPropertyTypeDefinition[],
): DataTypeDefinition {
  const next: DataTypeDefinition = { type };

  if (type === "objectRef" || type === "objectSet") {
    next.objectType =
      current.type === type
        ? (current.objectType ?? objectTypes[0]?.apiName ?? "")
        : (objectTypes[0]?.apiName ?? "");
  }
  if (type === "shared") {
    next.sharedPropertyType =
      current.type === type
        ? (current.sharedPropertyType ?? sharedPropertyTypes[0]?.apiName ?? "")
        : (sharedPropertyTypes[0]?.apiName ?? "");
  }
  if (type === "enum") {
    next.values = current.type === type ? (current.values ?? []) : [];
  }
  if (type === "array") {
    next.itemType =
      current.type === type && current.itemType ? current.itemType : { type: "string" };
  }
  if (type === "struct") {
    next.fields =
      current.type === type && current.fields
        ? current.fields
        : { value: { type: "string" } };
  }
  if (type === "decimal") {
    if (current.precision !== undefined) {
      next.precision = current.precision;
    }
    if (current.scale !== undefined) {
      next.scale = current.scale;
    }
  }
  if (type === "date" || type === "timestamp" || type === "time") {
    if (current.format) {
      next.format = current.format;
    }
  }

  return next;
}
