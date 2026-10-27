"use client";

import type {
  DataTypeDefinition,
  ObjectTypeDefinition,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";
import { dataTypeSummary } from "@/lib/ontology-designer";

import { DataTypeFields } from "@/components/ontology/designer/DataTypeFields";
import {
  Section,
  TextAreaField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";
import { Badge } from "@/components/ontology/ui";

type SharedPropertyFormProps = {
  sharedPropertyType: SharedPropertyTypeDefinition;
  objectTypes: ObjectTypeDefinition[];
  sharedPropertyTypes: SharedPropertyTypeDefinition[];
  isNewSharedProperty: boolean;
  disabled: boolean;
  issues: string[];
  onChange: (sharedPropertyType: SharedPropertyTypeDefinition) => void;
  onRename: (apiName: string) => void;
  onRemove: () => void;
};

export function SharedPropertyForm({
  sharedPropertyType,
  objectTypes,
  sharedPropertyTypes,
  isNewSharedProperty,
  disabled,
  issues,
  onChange,
  onRename,
  onRemove,
}: SharedPropertyFormProps) {
  const dataType = sharedPropertyType.dataType ?? { type: "string" };

  function update(patch: Partial<SharedPropertyTypeDefinition>) {
    onChange({ ...sharedPropertyType, ...patch });
  }

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Section
        title="共享属性"
        description="共享属性定义可复用的数据类型，可被对象属性或动作参数通过 dataType.shared 引用。"
        actions={
          <>
            <Badge tone="accent">{dataTypeSummary(dataType)}</Badge>
            {isNewSharedProperty ? (
              <button
                type="button"
                onClick={() => {
                  if (
                    window.confirm(
                      `删除尚未保存的共享属性 ${sharedPropertyType.apiName}？`,
                    )
                  ) {
                    onRemove();
                  }
                }}
                className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                删除新建共享属性
              </button>
            ) : null}
          </>
        }
      >
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="API name"
            value={sharedPropertyType.apiName}
            onChange={onRename}
            readOnly={!isNewSharedProperty}
            mono
            pattern="^[A-Z][A-Za-z0-9]*$"
            hint={
              isNewSharedProperty
                ? "大写字母开头，例如 Money。保存后不可在表单中改名。"
                : "已保存共享属性的 API name 只读，避免破坏对象和动作引用。"
            }
          />
          <TextField
            label="Display name"
            value={sharedPropertyType.displayName}
            onChange={(value) => update({ displayName: value })}
            placeholder="Money"
          />
          <TextAreaField
            label="Description"
            value={sharedPropertyType.description ?? ""}
            onChange={(value) => update({ description: value })}
            placeholder="这个共享属性代表什么？"
            className="md:col-span-2"
          />
          <DataTypeFields
            dataType={dataType}
            objectTypes={objectTypes}
            sharedPropertyTypes={sharedPropertyTypes}
            onChange={(next: DataTypeDefinition) => update({ dataType: next })}
          />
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
          共享属性检查通过：display name 和数据类型引用可解析。
        </p>
      )}
    </fieldset>
  );
}
