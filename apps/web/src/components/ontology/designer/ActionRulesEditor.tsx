"use client";

import type {
  ActionRuleDefinition,
  LinkTypeDefinition,
  ObjectTypeDefinition,
} from "@/lib/ontology-designer";
import { ACTION_RULE_TYPES } from "@/lib/ontology-designer";

import { KeyValueEditor } from "@/components/ontology/designer/ActionEditors";
import {
  Section,
  SelectField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";
import { Badge } from "@/components/ontology/ui";

type ActionRulesEditorProps = {
  rules: ActionRuleDefinition[];
  objectTypes: ObjectTypeDefinition[];
  linkTypes: LinkTypeDefinition[];
  parameterNames: string[];
  onChange: (rules: ActionRuleDefinition[]) => void;
};

export function ActionRulesEditor({
  rules,
  objectTypes,
  linkTypes,
  parameterNames,
  onChange,
}: ActionRulesEditorProps) {
  function replace(index: number, nextRule: ActionRuleDefinition) {
    onChange(rules.map((rule, ruleIndex) => (ruleIndex === index ? nextRule : rule)));
  }

  function update(index: number, patch: Partial<ActionRuleDefinition>) {
    replace(index, { ...rules[index], ...patch });
  }

  function remove(index: number) {
    if (rules.length <= 1) {
      return;
    }
    onChange(rules.filter((_, ruleIndex) => ruleIndex !== index));
  }

  function add() {
    onChange([
      ...rules,
      defaultActionRule("modifyObject", parameterNames, objectTypes, linkTypes),
    ]);
  }

  return (
    <Section
      title="规则"
      description="规则决定动作如何修改本体。assignments 的值支持字面量、$参数引用和合法 JSON；至少保留一条规则。"
      actions={
        <button
          type="button"
          onClick={add}
          className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
        >
          + 添加规则
        </button>
      }
    >
      <div className="space-y-4">
        {rules.map((rule, index) => (
          <article
            key={`${rule.type}-${index}`}
            className="rounded-xl border border-ink/10 bg-ink/[0.015] p-4"
          >
            <header className="flex flex-wrap items-center gap-2 border-b border-ink/10 pb-3">
              <Badge>{index + 1}</Badge>
              <Badge tone="accent">{rule.type}</Badge>
              <button
                type="button"
                onClick={() => remove(index)}
                disabled={rules.length <= 1}
                className="ml-auto rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-40"
              >
                删除规则
              </button>
            </header>

            <div className="mt-4 grid gap-4 md:grid-cols-2">
              <SelectField
                label="Rule type"
                value={rule.type}
                onChange={(type) =>
                  replace(index, defaultActionRule(type, parameterNames, objectTypes, linkTypes))
                }
                options={ACTION_RULE_TYPES.map((type) => ({ value: type, label: type }))}
                hint="切换类型会重建该规则的字段。"
              />

              {rule.type === "createObject" ? (
                <>
                  <SelectField
                    label="Object type"
                    value={String(rule.objectType ?? "")}
                    onChange={(value) => update(index, { objectType: value })}
                    options={objectTypes.map((item) => ({
                      value: item.apiName,
                      label: item.apiName,
                    }))}
                  />
                  <TextField
                    label="ID expression"
                    value={String(rule.id ?? "")}
                    onChange={(value) => update(index, { id: value })}
                    placeholder="$uuid"
                    mono
                    hint="可选；创建对象实例的 ID 表达式。"
                  />
                </>
              ) : null}

              {rule.type === "modifyObject" || rule.type === "deleteObject" ? (
                <TextField
                  label="Object expression"
                  value={String(rule.object ?? "")}
                  onChange={(value) => update(index, { object: value })}
                  placeholder="$refund"
                  mono
                  hint="引用参数时使用 $parameter。"
                />
              ) : null}

              {rule.type === "createLink" || rule.type === "deleteLink" ? (
                <>
                  <SelectField
                    label="Link type"
                    value={String(rule.linkType ?? "")}
                    onChange={(value) => update(index, { linkType: value })}
                    options={linkTypes.map((item) => ({
                      value: item.apiName,
                      label: item.apiName,
                    }))}
                  />
                  <TextField
                    label="From expression"
                    value={String(rule.from ?? "")}
                    onChange={(value) => update(index, { from: value })}
                    placeholder="$order"
                    mono
                  />
                  <TextField
                    label="To expression"
                    value={String(rule.to ?? "")}
                    onChange={(value) => update(index, { to: value })}
                    placeholder="$supplier"
                    mono
                  />
                </>
              ) : null}

              {rule.type === "function" ? (
                <>
                  <TextField
                    label="Function"
                    value={String(rule.function ?? "")}
                    onChange={(value) => update(index, { function: value })}
                    placeholder="namespace.functionName"
                    mono
                  />
                  <TextField
                    label="Output"
                    value={String(rule.output ?? "")}
                    onChange={(value) => update(index, { output: value })}
                    placeholder="$result"
                    mono
                    hint="可选。"
                  />
                </>
              ) : null}
            </div>

            {rule.type === "createObject" || rule.type === "modifyObject" ? (
              <div className="mt-4">
                <KeyValueEditor
                  label="Assignments"
                  value={asRecord(rule.assignments)}
                  onChange={(assignments) => update(index, { assignments })}
                  addLabel="添加赋值"
                  hint="合法 JSON 会按 JSON 解析；$refund、$now 等表达式保持字符串。"
                />
              </div>
            ) : null}

            {rule.type === "function" ? (
              <div className="mt-4">
                <KeyValueEditor
                  label="Inputs"
                  value={asRecord(rule.inputs)}
                  onChange={(inputs) => update(index, { inputs })}
                  addLabel="添加输入"
                  hint="输入值同样支持字面量和 JSON。"
                />
              </div>
            ) : null}
          </article>
        ))}
      </div>
    </Section>
  );
}

export function defaultActionRule(
  type: string,
  parameterNames: string[],
  objectTypes: ObjectTypeDefinition[],
  linkTypes: LinkTypeDefinition[],
): ActionRuleDefinition {
  const parameter = parameterNames[0] ? `$${parameterNames[0]}` : "$target";

  if (type === "createObject") {
    return {
      type,
      objectType: objectTypes[0]?.apiName ?? "",
      assignments: { field: "" },
    };
  }
  if (type === "deleteObject") {
    return { type, object: parameter };
  }
  if (type === "createLink" || type === "deleteLink") {
    return {
      type,
      linkType: linkTypes[0]?.apiName ?? "",
      from: parameter,
      to: "$target",
    };
  }
  if (type === "function") {
    return { type, function: "functionName", inputs: {} };
  }
  return {
    type: "modifyObject",
    object: parameter,
    assignments: { field: "" },
  };
}

function asRecord(value: unknown): Record<string, unknown> | undefined {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}
