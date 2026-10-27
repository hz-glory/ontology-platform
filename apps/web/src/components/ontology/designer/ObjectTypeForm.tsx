"use client";

import type {
  DataTypeDefinition,
  InterfaceDefinition,
  ObjectPropertyDefinition,
  ObjectTypeDefinition,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";
import {
  CLASSIFICATIONS,
  DATA_TYPE_OPTIONS,
  OBJECT_STATUSES,
  dataTypeSummary,
} from "@/lib/ontology-designer";

import {
  Badge,
  InlineCode,
} from "@/components/ontology/ui";
import {
  CheckboxField,
  Section,
  SelectField,
  TextAreaField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";

type ObjectTypeFormProps = {
  objectType: ObjectTypeDefinition;
  objectTypes: ObjectTypeDefinition[];
  interfaceTypes: InterfaceDefinition[];
  sharedPropertyTypes: SharedPropertyTypeDefinition[];
  isNewObjectType: boolean;
  savedPropertyNames: Set<string>;
  disabled: boolean;
  onChange: (objectType: ObjectTypeDefinition) => void;
  onRename: (apiName: string) => void;
  onRemoveObjectType: () => void;
  onAddProperty: () => void;
  onRemoveProperty: (apiName: string) => void;
  onUpdateProperty: (apiName: string, property: ObjectPropertyDefinition) => void;
  onRenameProperty: (oldApiName: string, newApiName: string) => void;
};

export function ObjectTypeForm({
  objectType,
  objectTypes,
  interfaceTypes,
  sharedPropertyTypes,
  isNewObjectType,
  savedPropertyNames,
  disabled,
  onChange,
  onRename,
  onRemoveObjectType,
  onAddProperty,
  onRemoveProperty,
  onUpdateProperty,
  onRenameProperty,
}: ObjectTypeFormProps) {
  const properties = objectType.properties ?? [];

  function update(patch: Partial<ObjectTypeDefinition>) {
    onChange({ ...objectType, ...patch });
  }

  function toggleInterface(apiName: string, checked: boolean) {
    const current = objectType.interfaces ?? [];
    update({
      interfaces: checked
        ? [...new Set([...current, apiName])]
        : current.filter((name) => name !== apiName),
    });
  }

  function property(apiName: string): ObjectPropertyDefinition | undefined {
    return properties.find((item) => item.apiName === apiName);
  }

  function updateProperty(apiName: string, patch: Partial<ObjectPropertyDefinition>) {
    const current = property(apiName);
    if (!current) {
      return;
    }
    onUpdateProperty(apiName, { ...current, ...patch });
  }

  function updatePropertyType(apiName: string, type: string) {
    const current = property(apiName);
    if (!current) {
      return;
    }
    onUpdateProperty(apiName, {
      ...current,
      dataType: nextDataType(current.dataType, type, objectTypes, sharedPropertyTypes),
    });
  }

  function updatePropertyDataType(apiName: string, patch: Partial<DataTypeDefinition>) {
    const current = property(apiName);
    if (!current) {
      return;
    }
    onUpdateProperty(apiName, {
      ...current,
      dataType: { ...current.dataType, ...patch },
    });
  }

  function renameProperty(current: ObjectPropertyDefinition, nextApiName: string) {
    if (current.apiName === nextApiName) {
      return;
    }
    onRenameProperty(current.apiName, nextApiName);
  }

  const propertyOptions = properties.map((item) => ({
    value: item.apiName,
    label: `${item.displayName || item.apiName} · ${item.apiName}`,
  }));

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Section
        title="对象类型"
        description="编辑展示名称、描述、状态和主键/标题键。API name 是引用键，已保存的对象类型不可在这里改名。"
        actions={
          <>
            <Badge tone={objectType.status === "active" ? "success" : "warning"}>
              {properties.length} properties
            </Badge>
            {isNewObjectType ? (
              <button
                type="button"
                onClick={onRemoveObjectType}
                className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                删除新建对象
              </button>
            ) : null}
          </>
        }
      >
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="API name"
            value={objectType.apiName}
            onChange={onRename}
            readOnly={!isNewObjectType}
            mono
            pattern="^[A-Z][A-Za-z0-9]*$"
            hint={
              isNewObjectType
                ? "大写字母开头，例如 PurchaseOrder。保存后不可在表单中改名。"
                : "已保存对象类型的 API name 只读，避免破坏关系与动作引用。"
            }
          />
          <TextField
            label="Display name"
            value={objectType.displayName}
            onChange={(value) => update({ displayName: value })}
            placeholder="Purchase order"
          />
          <TextField
            label="Plural display name"
            value={objectType.pluralDisplayName}
            onChange={(value) => update({ pluralDisplayName: value })}
            placeholder="Purchase orders"
          />
          <SelectField
            label="Status"
            value={objectType.status}
            onChange={(value) => update({ status: value })}
            options={OBJECT_STATUSES.map((status) => ({ value: status, label: status }))}
          />
          <SelectField
            label="Primary key"
            value={objectType.primaryKey}
            onChange={(value) => update({ primaryKey: value })}
            options={propertyOptions}
            hint="必须指向一个属性；发布前会做语义校验。"
          />
          <SelectField
            label="Title key"
            value={objectType.titleKey}
            onChange={(value) => update({ titleKey: value })}
            options={propertyOptions}
            hint="对象详情和引用展示使用的属性。"
          />
          <TextAreaField
            label="Description"
            value={objectType.description ?? ""}
            onChange={(value) => update({ description: value })}
            placeholder="这个对象类型代表什么业务实体？"
            className="md:col-span-2"
          />
          <div className="rounded-xl border border-ink/10 bg-ink/[0.015] px-4 py-3 md:col-span-2">
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-ink/45">
              Interfaces
            </p>
            {interfaceTypes.length === 0 ? (
              <p className="mt-2 text-xs leading-5 text-ink/45">
                当前 pack 没有接口。可以到“接口”页签新建接口后再回到这里关联。
              </p>
            ) : (
              <div className="mt-3 grid gap-2 md:grid-cols-2">
                {interfaceTypes.map((interfaceType) => (
                  <CheckboxField
                    key={interfaceType.apiName}
                    label={interfaceType.displayName || interfaceType.apiName}
                    hint={interfaceType.description ?? interfaceType.apiName}
                    checked={(objectType.interfaces ?? []).includes(
                      interfaceType.apiName,
                    )}
                    onChange={(checked) =>
                      toggleInterface(interfaceType.apiName, checked)
                    }
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </Section>

      <Section
        title="属性"
        description="属性决定对象实例的数据结构。复杂 default、validation、projections 和嵌套 array/struct 字段会原样保留，建议在 YAML 编辑器中维护。"
        actions={
          <button
            type="button"
            onClick={onAddProperty}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            + 添加属性
          </button>
        }
      >
        <div className="space-y-4">
          {properties.map((item, index) => {
            const isNewProperty = !savedPropertyNames.has(item.apiName) || isNewObjectType;
            const dataType = item.dataType ?? { type: "string" };
            return (
              <article
                key={`${item.apiName}-${index}`}
                className="rounded-xl border border-ink/10 bg-ink/[0.015] p-4"
              >
                <header className="flex flex-wrap items-center gap-2 border-b border-ink/10 pb-3">
                  <Badge>{index + 1}</Badge>
                  <InlineCode>{item.apiName}</InlineCode>
                  <Badge tone="accent">{dataTypeSummary(dataType)}</Badge>
                  {item.required ? <Badge tone="warning">required</Badge> : null}
                  <button
                    type="button"
                    onClick={() => {
                      if (
                        properties.length > 1 &&
                        window.confirm(`删除属性 ${item.apiName}？主键/标题键引用会被清空。`)
                      ) {
                        onRemoveProperty(item.apiName);
                      }
                    }}
                    disabled={properties.length <= 1}
                    className="ml-auto rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    删除
                  </button>
                </header>

                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <TextField
                    label="API name"
                    value={item.apiName}
                    onChange={(value) => renameProperty(item, value)}
                    readOnly={!isNewProperty}
                    mono
                    pattern="^[a-z][A-Za-z0-9]*$"
                    hint={
                      isNewProperty
                        ? "小写字母开头，例如 approvedAmount。"
                        : "已保存属性的 API name 只读。"
                    }
                  />
                  <TextField
                    label="Display name"
                    value={item.displayName}
                    onChange={(value) => updateProperty(item.apiName, { displayName: value })}
                  />
                  <SelectField
                    label="Data type"
                    value={dataType.type}
                    onChange={(value) => updatePropertyType(item.apiName, value)}
                    options={DATA_TYPE_OPTIONS.map((type) => ({ value: type, label: type }))}
                  />
                  {dataType.type === "objectRef" || dataType.type === "objectSet" ? (
                    <SelectField
                      label="Object type"
                      value={dataType.objectType ?? ""}
                      onChange={(value) =>
                        updatePropertyDataType(item.apiName, { objectType: value })
                      }
                      options={objectTypes.map((candidate) => ({
                        value: candidate.apiName,
                        label: candidate.apiName,
                      }))}
                    />
                  ) : null}
                  {dataType.type === "shared" ? (
                    <SelectField
                      label="Shared property type"
                      value={dataType.sharedPropertyType ?? ""}
                      onChange={(value) =>
                        updatePropertyDataType(item.apiName, { sharedPropertyType: value })
                      }
                      options={sharedPropertyTypes.map((candidate) => ({
                        value: candidate.apiName,
                        label: candidate.apiName,
                      }))}
                    />
                  ) : null}
                  {dataType.type === "enum" ? (
                    <TextField
                      label="Enum values"
                      value={(dataType.values ?? []).join(", ")}
                      onChange={(value) =>
                        updatePropertyDataType(item.apiName, {
                          values: value
                            .split(",")
                            .map((entry) => entry.trim())
                            .filter(Boolean),
                        })
                      }
                      hint="逗号分隔，例如 draft, approved, rejected。"
                    />
                  ) : null}
                  <SelectField
                    label="Classification"
                    value={item.classification ?? ""}
                    onChange={(value) =>
                      updateProperty(item.apiName, {
                        classification: value === "" ? undefined : value,
                      })
                    }
                    options={[
                      { value: "", label: "未设置" },
                      ...CLASSIFICATIONS.map((classification) => ({
                        value: classification,
                        label: classification,
                      })),
                    ]}
                  />
                  <TextAreaField
                    label="Description"
                    value={item.description ?? ""}
                    onChange={(value) => updateProperty(item.apiName, { description: value })}
                    className="md:col-span-2"
                  />
                </div>

                <div className="mt-4 grid gap-2 sm:grid-cols-3">
                  <CheckboxField
                    label="Required"
                    checked={Boolean(item.required)}
                    onChange={(checked) => updateProperty(item.apiName, { required: checked })}
                  />
                  <CheckboxField
                    label="Unique"
                    checked={Boolean(item.unique)}
                    onChange={(checked) => updateProperty(item.apiName, { unique: checked })}
                  />
                  <CheckboxField
                    label="Sensitive"
                    checked={Boolean(item.sensitive)}
                    onChange={(checked) => updateProperty(item.apiName, { sensitive: checked })}
                  />
                </div>

                {dataType.type === "array" || dataType.type === "struct" ? (
                  <p className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">
                    当前是 {dataType.type} 类型。嵌套 itemType/fields 未在此表单展开；切换类型会保留已有嵌套结构，
                    修改嵌套字段请使用 YAML 编辑器。
                  </p>
                ) : null}
              </article>
            );
          })}
        </div>
      </Section>
    </fieldset>
  );
}

function nextDataType(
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

  return next;
}
