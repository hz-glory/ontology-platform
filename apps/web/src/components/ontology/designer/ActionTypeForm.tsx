"use client";

import type {
  ActionParameterDefinition,
  ActionTypeDefinition,
  DataTypeDefinition,
  LinkTypeDefinition,
  ObjectTypeDefinition,
  PrincipalSetDefinition,
  SharedPropertyTypeDefinition,
} from "@/lib/ontology-designer";
import {
  AUTONOMY_LEVELS,
  CLASSIFICATIONS,
  DATA_TYPE_OPTIONS,
  OBJECT_STATUSES,
  RISK_TIERS,
  dataTypeSummary,
} from "@/lib/ontology-designer";

import { ActionEffectsEditor } from "@/components/ontology/designer/ActionEffectsEditor";
import { PrincipalSetEditor, splitCsv } from "@/components/ontology/designer/ActionEditors";
import { ActionRulesEditor } from "@/components/ontology/designer/ActionRulesEditor";
import {
  CheckboxField,
  Section,
  SelectField,
  TextAreaField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";
import { Badge, InlineCode } from "@/components/ontology/ui";

type ActionTypeFormProps = {
  actionType: ActionTypeDefinition;
  objectTypes: ObjectTypeDefinition[];
  linkTypes: LinkTypeDefinition[];
  sharedPropertyTypes: SharedPropertyTypeDefinition[];
  actionNames: string[];
  isNewActionType: boolean;
  savedParameterNames: Set<string>;
  disabled: boolean;
  issues: string[];
  onChange: (actionType: ActionTypeDefinition) => void;
  onRename: (apiName: string) => void;
  onRemove: () => void;
};

export function ActionTypeForm({
  actionType,
  objectTypes,
  linkTypes,
  sharedPropertyTypes,
  actionNames,
  isNewActionType,
  savedParameterNames,
  disabled,
  issues,
  onChange,
  onRename,
  onRemove,
}: ActionTypeFormProps) {
  const parameters = Array.isArray(actionType.parameters) ? actionType.parameters : [];
  const rules = Array.isArray(actionType.rules) ? actionType.rules : [];
  const permissions = actionType.permissions ?? { execute: {} };
  const objectRefParameters = parameters.filter(
    (parameter) =>
      parameter.dataType?.type === "objectRef" ||
      parameter.dataType?.type === "objectSet",
  );

  function update(patch: Partial<ActionTypeDefinition>) {
    onChange({ ...actionType, ...patch });
  }

  function updateParameter(index: number, patch: Partial<ActionParameterDefinition>) {
    update({
      parameters: parameters.map((parameter, parameterIndex) =>
        parameterIndex === index ? { ...parameter, ...patch } : parameter,
      ),
    });
  }

  function updateParameterType(index: number, type: string) {
    const parameter = parameters[index];
    updateParameter(index, {
      dataType: nextActionDataType(
        parameter.dataType,
        type,
        objectTypes,
        sharedPropertyTypes,
      ),
    });
  }

  function updateParameterDataType(index: number, patch: Partial<DataTypeDefinition>) {
    const parameter = parameters[index];
    updateParameter(index, {
      dataType: { ...parameter.dataType, ...patch },
    });
  }

  function updateParameterValidation(
    index: number,
    patch: NonNullable<ActionParameterDefinition["validation"]>,
  ) {
    const parameter = parameters[index];
    const next = {
      ...parameter.validation,
      engine: parameter.validation?.engine ?? "cel",
      ...patch,
    };
    const cleaned = stripUndefined(next);
    updateParameter(index, {
      validation: Object.keys(cleaned).length > 0 ? cleaned : undefined,
    });
  }

  function updateParameterForm(
    index: number,
    patch: NonNullable<ActionParameterDefinition["form"]>,
  ) {
    const parameter = parameters[index];
    const next = stripUndefined({
      ...parameter.form,
      ...patch,
    });
    if (!next.hidden && !next.helpText && !next.placeholder) {
      updateParameter(index, { form: undefined });
      return;
    }
    updateParameter(index, { form: next });
  }

  function renameParameter(index: number, nextName: string) {
    const parameter = parameters[index];
    if (parameter.name === nextName) {
      return;
    }
    if (parameters.some((item) => item.name === nextName)) {
      return;
    }
    updateParameter(index, { name: nextName });
  }

  function removeParameter(index: number) {
    const parameter = parameters[index];
    if (
      !window.confirm(
        `删除参数 ${parameter.name}？引用 $${parameter.name} 的规则会保留并显示引用问题。`,
      )
    ) {
      return;
    }
    update({
      parameters: parameters.filter((_, parameterIndex) => parameterIndex !== index),
    });
  }

  function addParameter() {
    const name = uniqueParameterName(parameters.map((parameter) => parameter.name));
    update({
      parameters: [
        ...parameters,
        {
          name,
          displayName: "New parameter",
          dataType: { type: "string" },
          required: false,
          multiple: false,
          sensitive: false,
        },
      ],
    });
  }

  function updatePermission(key: "execute" | "read" | "write", next: PrincipalSetDefinition) {
    update({
      permissions: {
        ...permissions,
        execute: permissions.execute ?? {},
        [key]: next,
      },
    });
  }

  function replaceGovernance(next: ActionTypeDefinition["governance"] | undefined) {
    if (!next) {
      update({ governance: undefined });
      return;
    }
    const cleaned = stripUndefined({ ...next });
    update({ governance: Object.keys(cleaned).length > 0 ? cleaned : undefined });
  }

  function updateGovernance(
    patch: NonNullable<ActionTypeDefinition["governance"]>,
  ) {
    replaceGovernance({
      ...(actionType.governance ?? {}),
      ...patch,
    });
  }

  function updateAutonomy(
    patch: NonNullable<NonNullable<ActionTypeDefinition["governance"]>["autonomy"]>,
  ) {
    const current = actionType.governance?.autonomy ?? {};
    const next = stripUndefined({ ...current, ...patch });
    const governance = { ...(actionType.governance ?? {}) };
    if (Object.keys(next).length === 0) {
      delete governance.autonomy;
    } else {
      governance.autonomy = next;
    }
    replaceGovernance(governance);
  }

  function updateApproval(
    patch: NonNullable<
      NonNullable<NonNullable<ActionTypeDefinition["governance"]>["autonomy"]>["approval"]
    >,
  ) {
    const autonomy = actionType.governance?.autonomy ?? {};
    const current = autonomy.approval ?? {};
    const next = stripUndefined({ ...current, ...patch });
    if (Object.keys(next).length === 0) {
      const nextAutonomy = { ...autonomy };
      delete nextAutonomy.approval;
      updateAutonomy(nextAutonomy);
      return;
    }
    updateAutonomy({ approval: next });
  }

  function updateCompensation(
    patch: Partial<
      NonNullable<NonNullable<ActionTypeDefinition["governance"]>["compensation"]>
    >,
  ) {
    const current = actionType.governance?.compensation ?? { action: "" };
    const next = stripUndefined({ ...current, ...patch });
    const governance = { ...(actionType.governance ?? {}) };
    if (!next.action && !next.window && !next.mode) {
      delete governance.compensation;
    } else {
      governance.compensation = next;
    }
    replaceGovernance(governance);
  }

  function updateBudget(
    patch: NonNullable<NonNullable<ActionTypeDefinition["governance"]>["budget"]>,
  ) {
    const current = actionType.governance?.budget ?? {};
    const next = stripUndefined({ ...current, ...patch });
    const governance = { ...(actionType.governance ?? {}) };
    if (Object.keys(next).length === 0) {
      delete governance.budget;
    } else {
      governance.budget = next;
    }
    replaceGovernance(governance);
  }

  const governance = actionType.governance ?? {};
  const autonomy = governance.autonomy ?? {};
  const approval = autonomy.approval ?? {};
  const compensation = governance.compensation;
  const budget = governance.budget;

  return (
    <fieldset disabled={disabled} className="space-y-5">
      <Section
        title="动作类型"
        description="动作是 AI agent 与业务用户可调用的契约。这里维护参数、规则、权限、治理和副作用；execution、audit、projections 等高级字段保留原值。"
        actions={
          <>
            <Badge tone="accent">{parameters.length} parameters</Badge>
            <Badge>{rules.length} rules</Badge>
            {isNewActionType ? (
              <button
                type="button"
                onClick={() => {
                  if (window.confirm(`删除尚未保存的动作类型 ${actionType.apiName}？`)) {
                    onRemove();
                  }
                }}
                className="rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
              >
                删除新建动作
              </button>
            ) : null}
          </>
        }
      >
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="API name"
            value={actionType.apiName}
            onChange={onRename}
            readOnly={!isNewActionType}
            mono
            pattern="^[A-Z][A-Za-z0-9]*$"
            hint={
              isNewActionType
                ? "大写字母开头，例如 ApproveRefund。保存后不可在表单中改名。"
                : "已保存动作的 API name 只读。"
            }
          />
          <TextField
            label="Display name"
            value={actionType.displayName}
            onChange={(value) => update({ displayName: value })}
            placeholder="Approve refund"
          />
          <SelectField
            label="Status"
            value={actionType.status}
            onChange={(value) => update({ status: value })}
            options={OBJECT_STATUSES.map((status) => ({ value: status, label: status }))}
          />
          <div className="rounded-lg border border-ink/10 bg-ink/[0.015] px-3 py-2.5 text-xs leading-5 text-ink/55">
            {objectRefParameters.length === 0 ? (
              <>未声明 objectRef / objectSet 参数，动作没有对象目标。</>
            ) : objectRefParameters.length === 1 ? (
              <>
                目标对象：{objectRefParameters[0].dataType.objectType || "—"}，参数{" "}
                <span className="font-mono">${objectRefParameters[0].name}</span>。
              </>
            ) : (
              <>
                检测到 {objectRefParameters.length} 个 objectRef / objectSet 参数。安装时目标可能歧义
                （ACTION_TARGET_AMBIGUOUS）。
              </>
            )}
          </div>
          <TextAreaField
            label="Description"
            value={actionType.description ?? ""}
            onChange={(value) => update({ description: value })}
            placeholder="这个动作完成什么业务操作？"
            className="md:col-span-2"
          />
        </div>
      </Section>

      <Section
        title="参数"
        description="参数是动作输入契约。对象引用参数决定动作目标；校验和表单提示可选。复杂 options/default 会保留原值，建议在 YAML 编辑器中维护。"
        actions={
          <button
            type="button"
            onClick={addParameter}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            + 添加参数
          </button>
        }
      >
        {parameters.length === 0 ? (
          <p className="text-sm text-ink/45">暂无参数。动作可以没有参数，但对象操作通常需要一个对象引用参数。</p>
        ) : (
          <div className="space-y-4">
            {parameters.map((parameter, index) => {
              const nameReadOnly = savedParameterNames.has(parameter.name);
              const dataType = parameter.dataType ?? { type: "string" };
              const validation = parameter.validation;
              return (
                <article
                  key={`${parameter.name}-${index}`}
                  className="rounded-xl border border-ink/10 bg-ink/[0.015] p-4"
                >
                  <header className="flex flex-wrap items-center gap-2 border-b border-ink/10 pb-3">
                    <Badge>{index + 1}</Badge>
                    <InlineCode>{parameter.name}</InlineCode>
                    <Badge tone="accent">{dataTypeSummary(dataType)}</Badge>
                    {parameter.required ? <Badge tone="warning">required</Badge> : null}
                    <button
                      type="button"
                      onClick={() => removeParameter(index)}
                      className="ml-auto rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                    >
                      删除
                    </button>
                  </header>

                  <div className="mt-4 grid gap-4 md:grid-cols-2">
                    <TextField
                      label="Name"
                      value={parameter.name}
                      onChange={(value) => renameParameter(index, value)}
                      readOnly={nameReadOnly}
                      mono
                      pattern="^[a-z][A-Za-z0-9]*$"
                      hint={
                        nameReadOnly
                          ? "已保存参数的 name 只读，避免破坏规则里的 $引用。"
                          : "小写字母开头，例如 approvedAmount。规则通过 $name 引用。"
                      }
                    />
                    <TextField
                      label="Display name"
                      value={parameter.displayName}
                      onChange={(value) => updateParameter(index, { displayName: value })}
                    />
                    <SelectField
                      label="Data type"
                      value={dataType.type}
                      onChange={(value) => updateParameterType(index, value)}
                      options={DATA_TYPE_OPTIONS.map((type) => ({
                        value: type,
                        label: type,
                      }))}
                    />
                    {dataType.type === "objectRef" || dataType.type === "objectSet" ? (
                      <SelectField
                        label="Object type"
                        value={dataType.objectType ?? ""}
                        onChange={(value) =>
                          updateParameterDataType(index, { objectType: value })
                        }
                        options={objectTypes.map((objectType) => ({
                          value: objectType.apiName,
                          label: objectType.apiName,
                        }))}
                      />
                    ) : null}
                    {dataType.type === "shared" ? (
                      <SelectField
                        label="Shared property"
                        value={dataType.sharedPropertyType ?? ""}
                        onChange={(value) =>
                          updateParameterDataType(index, { sharedPropertyType: value })
                        }
                        options={sharedPropertyTypes.map((shared) => ({
                          value: shared.apiName,
                          label: shared.apiName,
                        }))}
                      />
                    ) : null}
                    {dataType.type === "enum" ? (
                      <TextField
                        label="Enum values"
                        value={(dataType.values ?? []).join(", ")}
                        onChange={(value) =>
                          updateParameterDataType(index, {
                            values: splitCsv(value),
                          })
                        }
                        hint="逗号分隔，例如 approved, rejected。"
                      />
                    ) : null}
                    <SelectField
                      label="Classification"
                      value={parameter.classification ?? ""}
                      onChange={(value) =>
                        updateParameter(index, {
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
                    <TextField
                      label="Default from"
                      value={parameter.defaultFrom ?? ""}
                      onChange={(value) =>
                        updateParameter(index, {
                          defaultFrom: value === "" ? undefined : value,
                        })
                      }
                      placeholder="$currentUser.id"
                      mono
                      hint="可选，默认值表达式。"
                    />
                    <TextField
                      label="Form help text"
                      value={parameter.form?.helpText ?? ""}
                      onChange={(value) => updateParameterForm(index, { helpText: value })}
                      placeholder="面向业务用户的说明"
                      hint="可选。"
                    />
                    <TextField
                      label="Form placeholder"
                      value={parameter.form?.placeholder ?? ""}
                      onChange={(value) => updateParameterForm(index, { placeholder: value })}
                      placeholder="输入提示"
                      hint="可选。"
                    />
                    <TextAreaField
                      label="Description"
                      value={parameter.description ?? ""}
                      onChange={(value) => updateParameter(index, { description: value })}
                      className="md:col-span-2"
                    />
                  </div>

                  <div className="mt-3 grid gap-2 sm:grid-cols-3">
                    <CheckboxField
                      label="Required"
                      checked={Boolean(parameter.required)}
                      onChange={(checked) => updateParameter(index, { required: checked })}
                    />
                    <CheckboxField
                      label="Multiple"
                      checked={Boolean(parameter.multiple)}
                      onChange={(checked) => updateParameter(index, { multiple: checked })}
                    />
                    <CheckboxField
                      label="Sensitive"
                      checked={Boolean(parameter.sensitive)}
                      onChange={(checked) => updateParameter(index, { sensitive: checked })}
                    />
                    <CheckboxField
                      label="Hidden in form"
                      checked={Boolean(parameter.form?.hidden)}
                      onChange={(checked) => updateParameterForm(index, { hidden: checked })}
                    />
                  </div>

                  <div className="mt-4 rounded-xl border border-ink/10 bg-white p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold uppercase tracking-[0.12em] text-ink/45">
                        Validation
                      </span>
                      <Badge tone={validation ? "warning" : "neutral"}>
                        {validation ? "configured" : "optional"}
                      </Badge>
                    </div>
                    <div className="mt-3 grid gap-3 md:grid-cols-3">
                      <SelectField
                        label="Engine"
                        value={validation?.engine ?? "cel"}
                        onChange={(value) =>
                          updateParameterValidation(index, { engine: value })
                        }
                        options={[
                          { value: "cel", label: "cel" },
                          { value: "regex", label: "regex" },
                        ]}
                      />
                      <TextField
                        label="Expression"
                        value={validation?.expression ?? ""}
                        onChange={(value) =>
                          updateParameterValidation(index, { expression: value })
                        }
                        placeholder="size(reason) >= 10"
                        mono
                      />
                      <TextField
                        label="Message"
                        value={validation?.message ?? ""}
                        onChange={(value) =>
                          updateParameterValidation(index, { message: value })
                        }
                        placeholder="校验失败提示"
                      />
                    </div>
                    <p className="mt-2 text-xs leading-5 text-ink/40">
                      填写 engine 和 expression 后会写入 validation；留空则保留原值。
                    </p>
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
        )}
      </Section>

      <ActionRulesEditor
        rules={rules}
        objectTypes={objectTypes}
        linkTypes={linkTypes}
        parameterNames={parameters.map((parameter) => parameter.name)}
        onChange={(nextRules) => update({ rules: nextRules })}
      />

      <ActionEffectsEditor
        criteria={actionType.submissionCriteria ?? []}
        sideEffects={actionType.sideEffects ?? []}
        onCriteriaChange={(next) =>
          update({ submissionCriteria: next.length > 0 ? next : undefined })
        }
        onSideEffectsChange={(next) =>
          update({ sideEffects: next.length > 0 ? next : undefined })
        }
      />

      <Section
        title="权限"
        description="execute 是必需权限；read/write 可选。主体可以是 roles、groups 或 users，多个值用逗号分隔。"
      >
        <div className="space-y-3">
          <PrincipalSetEditor
            title="Execute"
            principalSet={permissions.execute}
            onChange={(next) => updatePermission("execute", next)}
            hint="允许调用这个动作的主体。"
          />
          <PrincipalSetEditor
            title="Read"
            principalSet={permissions.read}
            onChange={(next) => updatePermission("read", next)}
            hint="可选，读取动作定义或结果的主体。"
          />
          <PrincipalSetEditor
            title="Write"
            principalSet={permissions.write}
            onChange={(next) => updatePermission("write", next)}
            hint="可选，修改动作配置的主体。"
          />
        </div>
      </Section>

      <Section
        title="治理"
        description="治理策略决定风险、自治等级、审批、补偿和预算。compensation.action 必须引用一个动作；留空字段不会写入。"
      >
        <div className="grid gap-4 md:grid-cols-2">
          <SelectField
            label="Risk tier"
            value={governance.riskTier ?? ""}
            onChange={(value) =>
              updateGovernance({ riskTier: value === "" ? undefined : value })
            }
            options={[
              { value: "", label: "未设置" },
              ...RISK_TIERS.map((riskTier) => ({
                value: riskTier,
                label: riskTier,
              })),
            ]}
          />
          <SelectField
            label="Max autonomy"
            value={autonomy.maxLevel ?? ""}
            onChange={(value) =>
              updateAutonomy({ maxLevel: value === "" ? undefined : value })
            }
            options={[
              { value: "", label: "未设置" },
              ...AUTONOMY_LEVELS.map((level) => ({ value: level, label: level })),
            ]}
          />
        </div>

        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          <CheckboxField
            label="Requires human approval"
            checked={Boolean(autonomy.requiresHumanApproval)}
            onChange={(checked) =>
              updateAutonomy({ requiresHumanApproval: checked })
            }
          />
          <CheckboxField
            label="Reversible"
            checked={Boolean(governance.reversible)}
            onChange={(checked) => updateGovernance({ reversible: checked })}
          />
          <CheckboxField
            label="Dry run only"
            checked={Boolean(governance.dryRun)}
            onChange={(checked) => updateGovernance({ dryRun: checked })}
          />
        </div>

        <div className="mt-5 rounded-xl border border-ink/10 bg-white p-4">
          <div className="flex items-center gap-2">
            <h4 className="text-sm font-semibold">审批</h4>
            <Badge tone={approval && Object.keys(approval).length > 0 ? "warning" : "neutral"}>
              {approval && Object.keys(approval).length > 0 ? "configured" : "optional"}
            </Badge>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <TextField
              label="Roles"
              value={(approval.roles ?? []).join(", ")}
              onChange={(value) => updateApproval({ roles: splitCsv(value) })}
              hint="逗号分隔。"
            />
            <TextField
              label="Groups"
              value={(approval.groups ?? []).join(", ")}
              onChange={(value) => updateApproval({ groups: splitCsv(value) })}
              hint="逗号分隔。"
            />
            <TextField
              label="Users"
              value={(approval.users ?? []).join(", ")}
              onChange={(value) => updateApproval({ users: splitCsv(value) })}
              hint="逗号分隔。"
            />
            <TextField
              label="Quorum"
              value={approval.quorum?.toString() ?? ""}
              onChange={(value) => {
                const parsed = value === "" ? undefined : Number(value);
                updateApproval({
                  quorum:
                    parsed === undefined || Number.isNaN(parsed) ? undefined : parsed,
                });
              }}
              type="number"
              hint="最少审批人数。"
            />
            <TextField
              label="Timeout"
              value={approval.timeout ?? ""}
              onChange={(value) =>
                updateApproval({ timeout: value === "" ? undefined : value })
              }
              placeholder="PT24H"
              mono
              hint="ISO 8601 duration。"
            />
          </div>
        </div>

        <div className="mt-4 rounded-xl border border-ink/10 bg-white p-4">
          <div className="flex items-center gap-2">
            <h4 className="text-sm font-semibold">补偿与预算</h4>
            <Badge tone={compensation ? "warning" : "neutral"}>
              {compensation ? "configured" : "optional"}
            </Badge>
          </div>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <SelectField
              label="Compensation action"
              value={compensation?.action ?? ""}
              onChange={(value) =>
                updateCompensation({ action: value === "" ? undefined : value })
              }
              options={[
                { value: "", label: "未设置" },
                ...actionNames.map((name) => ({ value: name, label: name })),
              ]}
              hint="补偿动作的 API name。"
            />
            <TextField
              label="Compensation window"
              value={compensation?.window ?? ""}
              onChange={(value) =>
                updateCompensation({ window: value === "" ? undefined : value })
              }
              placeholder="PT1H"
              mono
              hint="ISO 8601 duration。"
            />
            <SelectField
              label="Compensation mode"
              value={compensation?.mode ?? ""}
              onChange={(value) =>
                updateCompensation({ mode: value === "" ? undefined : value })
              }
              options={[
                { value: "", label: "未设置" },
                { value: "automatic", label: "automatic" },
                { value: "manual", label: "manual" },
              ]}
            />
            <TextField
              label="Budget max cost (USD)"
              value={budget?.maxCostUsd?.toString() ?? ""}
              onChange={(value) => {
                const parsed = value === "" ? undefined : Number(value);
                updateBudget({
                  maxCostUsd:
                    parsed === undefined || Number.isNaN(parsed) ? undefined : parsed,
                });
              }}
              type="number"
              hint="可选，非负数。"
            />
            <TextField
              label="Budget max duration"
              value={budget?.maxDuration ?? ""}
              onChange={(value) =>
                updateBudget({ maxDuration: value === "" ? undefined : value })
              }
              placeholder="PT10M"
              mono
              hint="ISO 8601 duration。"
            />
          </div>
        </div>
      </Section>

      <section className="rounded-2xl border border-ink/10 bg-ink/[0.025] px-4 py-3 text-xs leading-5 text-ink/55">
        execution、audit、projections 以及未在此表单展开的 options/default 字段会原样保留，可在 YAML
        编辑器中继续维护。
      </section>

      {issues.length > 0 ? (
        <section className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950">
          <div className="flex items-center gap-2">
            <Badge tone="warning">动作检查</Badge>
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
          动作检查通过：参数、规则、权限和副作用引用可解析。
        </p>
      )}
    </fieldset>
  );
}

function nextActionDataType(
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

function uniqueParameterName(existing: string[]): string {
  let index = existing.length + 1;
  let name = `parameter${index}`;
  while (existing.includes(name)) {
    index += 1;
    name = `parameter${index}`;
  }
  return name;
}

function stripUndefined<T extends Record<string, unknown>>(value: T): T {
  for (const key of Object.keys(value)) {
    if (value[key] === undefined) {
      delete value[key];
    }
  }
  return value;
}
