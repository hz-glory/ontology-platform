"use client";

import type {
  DataTypeDefinition,
  InterfaceDefinition,
  InterfacePropertyDefinition,
  ObjectTypeDefinition,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";
import {
  CLASSIFICATIONS,
  dataTypeSummary,
} from "@/lib/ontology-designer";

import {
  Badge,
  InlineCode,
} from "@/components/ontology/ui";
import { DataTypeFields } from "@/components/ontology/designer/DataTypeFields";
import {
  CheckboxField,
  Section,
  SelectField,
  TextAreaField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";

type InterfaceFormProps = {
  interfaceType: InterfaceDefinition;
  objectTypes: ObjectTypeDefinition[];
  sharedPropertyTypes: SharedPropertyTypeDefinition[];
  implementers: string[];
  isNewInterface: boolean;
  savedPropertyNames: Set<string>;
  disabled: boolean;
  issues: string[];
  onChange: (interfaceType: InterfaceDefinition) => void;
  onRename: (apiName: string) => void;
  onRemoveInterface: () => void;
  onAddProperty: () => void;
  onRemoveProperty: (apiName: string) => void;
  onUpdateProperty: (apiName: string, property: InterfacePropertyDefinition) => void;
  onRenameProperty: (oldApiName: string, newApiName: string) => void;
};

export function InterfaceForm({
  interfaceType,
  objectTypes,
  sharedPropertyTypes,
  implementers,
  isNewInterface,
  savedPropertyNames,
  disabled,
  issues,
  onChange,
  onRename,
  onRemoveInterface,
  onAddProperty,
  onRemoveProperty,
  onUpdateProperty,
  onRenameProperty,
}: InterfaceFormProps) {
  const properties = interfaceType.properties ?? [];

  function update(patch: Partial<InterfaceDefinition>) {
    onChange({ ...interfaceType, ...patch });
  }

  function property(apiName: string): InterfacePropertyDefinition | undefined {
    return properties.find((item) => item.apiName === apiName);
  }

  function updateProperty(
    apiName: string,
    patch: Partial<InterfacePropertyDefinition>,
  ) {
    const current = property(apiName);
    if (!current) {
      return;
    }
    onUpdateProperty(apiName, { ...current, ...patch });
  }

  function renameProperty(
    current: InterfacePropertyDefinition,
    nextApiName: string,
  ) {
    if (current.apiName === nextApiName) {
      return;
    }
    onRenameProperty(current.apiName, nextApiName);
  }

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Section
        title="接口"
        description="接口定义一组对象类型可以实现的共享属性契约。对象类型通过 interfaces 引用接口，接口属性本身不会自动写入对象。"
        actions={
          <>
            <Badge tone="accent">{properties.length} properties</Badge>
            {implementers.length > 0 ? (
              <Badge>{implementers.length} implementers</Badge>
            ) : null}
            {isNewInterface ? (
              <button
                type="button"
                onClick={onRemoveInterface}
                className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                删除新建接口
              </button>
            ) : null}
          </>
        }
      >
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="API name"
            value={interfaceType.apiName}
            onChange={onRename}
            readOnly={!isNewInterface}
            mono
            pattern="^[A-Z][A-Za-z0-9]*$"
            hint={
              isNewInterface
                ? "大写字母开头，例如 Approvable。保存后不可在表单中改名。"
                : "已保存接口的 API name 只读，避免破坏对象类型引用。"
            }
          />
          <TextField
            label="Display name"
            value={interfaceType.displayName}
            onChange={(value) => update({ displayName: value })}
            placeholder="Approvable"
          />
          <TextAreaField
            label="Description"
            value={interfaceType.description ?? ""}
            onChange={(value) => update({ description: value })}
            placeholder="这个接口代表什么能力或契约？"
            className="md:col-span-2"
          />
          {implementers.length > 0 ? (
            <div className="rounded-xl border border-ink/10 bg-ink/[0.015] px-4 py-3 md:col-span-2">
              <p className="text-xs font-semibold uppercase tracking-[0.12em] text-ink/45">
                Implemented by
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {implementers.map((name) => (
                  <InlineCode key={name}>{name}</InlineCode>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      </Section>

      <Section
        title="接口属性"
        description="接口至少需要一个属性。复杂 default、validation、projections 和嵌套 array/struct 字段会原样保留，建议在 YAML 编辑器中维护。"
        actions={
          <button
            type="button"
            onClick={onAddProperty}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            + 添加接口属性
          </button>
        }
      >
        <div className="space-y-4">
          {properties.map((item, index) => {
            const isNewProperty = !savedPropertyNames.has(item.apiName) || isNewInterface;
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
                        window.confirm(`删除接口属性 ${item.apiName}？`)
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
                        ? "小写字母开头，例如 approvedAt。"
                        : "已保存接口属性的 API name 只读。"
                    }
                  />
                  <TextField
                    label="Display name"
                    value={item.displayName}
                    onChange={(value) =>
                      updateProperty(item.apiName, { displayName: value })
                    }
                  />
                  <DataTypeFields
                    dataType={dataType}
                    objectTypes={objectTypes}
                    sharedPropertyTypes={sharedPropertyTypes}
                    onChange={(next: DataTypeDefinition) =>
                      updateProperty(item.apiName, { dataType: next })
                    }
                  />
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
                    onChange={(value) =>
                      updateProperty(item.apiName, { description: value })
                    }
                    className="md:col-span-2"
                  />
                </div>

                <div className="mt-4 grid gap-2 sm:grid-cols-3">
                  <CheckboxField
                    label="Required"
                    checked={Boolean(item.required)}
                    onChange={(checked) =>
                      updateProperty(item.apiName, { required: checked })
                    }
                  />
                  <CheckboxField
                    label="Unique"
                    checked={Boolean(item.unique)}
                    onChange={(checked) =>
                      updateProperty(item.apiName, { unique: checked })
                    }
                  />
                  <CheckboxField
                    label="Sensitive"
                    checked={Boolean(item.sensitive)}
                    onChange={(checked) =>
                      updateProperty(item.apiName, { sensitive: checked })
                    }
                  />
                </div>
              </article>
            );
          })}
        </div>
      </Section>

      {issues.length > 0 ? (
        <section className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <div className="flex items-center gap-2">
            <Badge tone="warning">引用检查</Badge>
            <span className="text-xs font-medium">{issues.length} 个问题</span>
          </div>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-xs leading-5">
            {issues.map((issue, index) => (
              <li key={`${issue}-${index}`}>{issue}</li>
            ))}
          </ul>
        </section>
      ) : (
        <p className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs leading-5 text-emerald-900">
          接口检查通过：至少有一个属性，属性名不重复，数据类型引用可解析。
        </p>
      )}
    </fieldset>
  );
}
