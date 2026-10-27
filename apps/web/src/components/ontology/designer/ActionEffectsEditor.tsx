"use client";

import type {
  SideEffectDefinition,
  SubmissionCriterionDefinition,
} from "@/lib/ontology-designer";
import {
  CRITERION_ENGINES,
  CRITERION_SEVERITIES,
  DELIVERY_MODES,
  SIDE_EFFECT_TYPES,
} from "@/lib/ontology-designer";

import { KeyValueEditor } from "@/components/ontology/designer/ActionEditors";
import {
  Section,
  SelectField,
  TextField,
} from "@/components/ontology/designer/DesignerFields";
import { Badge } from "@/components/ontology/ui";

type ActionEffectsEditorProps = {
  criteria: SubmissionCriterionDefinition[];
  sideEffects: SideEffectDefinition[];
  onCriteriaChange: (criteria: SubmissionCriterionDefinition[]) => void;
  onSideEffectsChange: (sideEffects: SideEffectDefinition[]) => void;
};

export function ActionEffectsEditor({
  criteria,
  sideEffects,
  onCriteriaChange,
  onSideEffectsChange,
}: ActionEffectsEditorProps) {
  function updateCriterion(index: number, patch: Partial<SubmissionCriterionDefinition>) {
    onCriteriaChange(
      criteria.map((criterion, criterionIndex) =>
        criterionIndex === index ? { ...criterion, ...patch } : criterion,
      ),
    );
  }

  function changeCriterionEngine(index: number, engine: SubmissionCriterionDefinition["engine"]) {
    const current = criteria[index];
    const next = { ...current, engine };
    if (engine === "cel") {
      delete next.policy;
      delete next.query;
    } else {
      delete next.expression;
    }
    onCriteriaChange(
      criteria.map((criterion, criterionIndex) =>
        criterionIndex === index ? next : criterion,
      ),
    );
  }

  function addCriterion() {
    onCriteriaChange([
      ...criteria,
      { engine: "cel", expression: "", message: "", severity: "error" },
    ]);
  }

  function removeCriterion(index: number) {
    onCriteriaChange(criteria.filter((_, criterionIndex) => criterionIndex !== index));
  }

  function updateEffect(index: number, patch: Partial<SideEffectDefinition>) {
    onSideEffectsChange(
      sideEffects.map((effect, effectIndex) =>
        effectIndex === index ? { ...effect, ...patch } : effect,
      ),
    );
  }

  function changeEffectType(index: number, type: SideEffectDefinition["type"]) {
    const current = sideEffects[index];
    const next = { ...current, type };
    if (type !== "event") {
      delete next.topic;
    }
    if (type !== "webhook") {
      delete next.url;
    }
    if (type !== "notification") {
      delete next.template;
    }
    onSideEffectsChange(
      sideEffects.map((effect, effectIndex) => (effectIndex === index ? next : effect)),
    );
  }

  function updateRetry(
    index: number,
    patch: { maxAttempts?: number; backoff?: string },
  ) {
    const current = sideEffects[index];
    const nextRetry = { ...(current.retry ?? {}), ...patch };
    if (nextRetry.maxAttempts === undefined) {
      delete nextRetry.maxAttempts;
    }
    if (!nextRetry.backoff) {
      delete nextRetry.backoff;
    }
    const nextEffect = { ...current };
    if (Object.keys(nextRetry).length === 0) {
      delete nextEffect.retry;
    } else {
      nextEffect.retry = nextRetry;
    }
    onSideEffectsChange(
      sideEffects.map((effect, effectIndex) =>
        effectIndex === index ? nextEffect : effect,
      ),
    );
  }

  function addEffect() {
    onSideEffectsChange([
      ...sideEffects,
      {
        type: "event",
        topic: "",
        payload: {},
        delivery: "outbox",
        idempotencyKey: "$action.id",
      },
    ]);
  }

  function removeEffect(index: number) {
    onSideEffectsChange(sideEffects.filter((_, effectIndex) => effectIndex !== index));
  }

  return (
    <>
      <Section
        title="提交条件"
        description="在动作执行前校验业务条件。CEL 使用 expression，OPA 使用 policy + query；error 会阻断提交，warning 只提示。"
        actions={
          <button
            type="button"
            onClick={addCriterion}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            + 添加条件
          </button>
        }
      >
        {criteria.length === 0 ? (
          <p className="text-sm text-ink/45">暂无提交条件。</p>
        ) : (
          <div className="space-y-4">
            {criteria.map((criterion, index) => (
              <article
                key={index}
                className="rounded-xl border border-ink/10 bg-ink/[0.015] p-4"
              >
                <header className="flex flex-wrap items-center gap-2 border-b border-ink/10 pb-3">
                  <Badge>{index + 1}</Badge>
                  <Badge tone={criterion.severity === "error" ? "danger" : "warning"}>
                    {criterion.severity}
                  </Badge>
                  <span className="font-mono text-xs text-ink/40">{criterion.engine}</span>
                  <button
                    type="button"
                    onClick={() => removeCriterion(index)}
                    className="ml-auto rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                  >
                    删除
                  </button>
                </header>
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <SelectField
                    label="Engine"
                    value={criterion.engine}
                    onChange={(value) =>
                      changeCriterionEngine(
                        index,
                        value as SubmissionCriterionDefinition["engine"],
                      )
                    }
                    options={CRITERION_ENGINES.map((engine) => ({
                      value: engine,
                      label: engine,
                    }))}
                  />
                  <SelectField
                    label="Severity"
                    value={criterion.severity}
                    onChange={(value) =>
                      updateCriterion(index, {
                        severity: value as SubmissionCriterionDefinition["severity"],
                      })
                    }
                    options={CRITERION_SEVERITIES.map((severity) => ({
                      value: severity,
                      label: severity,
                    }))}
                  />
                  {criterion.engine === "cel" ? (
                    <TextField
                      label="Expression"
                      value={criterion.expression ?? ""}
                      onChange={(value) => updateCriterion(index, { expression: value })}
                      placeholder="size(reason) >= 10"
                      mono
                      className="md:col-span-2"
                    />
                  ) : (
                    <>
                      <TextField
                        label="Policy"
                        value={criterion.policy ?? ""}
                        onChange={(value) => updateCriterion(index, { policy: value })}
                        placeholder="odp/actions/refund"
                        mono
                      />
                      <TextField
                        label="Query"
                        value={criterion.query ?? ""}
                        onChange={(value) => updateCriterion(index, { query: value })}
                        placeholder="data.odp.allow"
                        mono
                      />
                    </>
                  )}
                  <TextField
                    label="Message"
                    value={criterion.message}
                    onChange={(value) => updateCriterion(index, { message: value })}
                    placeholder="给业务用户的提示"
                    className="md:col-span-2"
                  />
                </div>
              </article>
            ))}
          </div>
        )}
      </Section>

      <Section
        title="副作用"
        description="动作成功后的事件、Webhook 或通知。payload 支持 $ 表达式和合法 JSON；delivery 与 idempotencyKey 是可靠投递的基础。"
        actions={
          <button
            type="button"
            onClick={addEffect}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            + 添加副作用
          </button>
        }
      >
        {sideEffects.length === 0 ? (
          <p className="text-sm text-ink/45">暂无副作用。</p>
        ) : (
          <div className="space-y-4">
            {sideEffects.map((effect, index) => (
              <article
                key={index}
                className="rounded-xl border border-ink/10 bg-ink/[0.015] p-4"
              >
                <header className="flex flex-wrap items-center gap-2 border-b border-ink/10 pb-3">
                  <Badge>{index + 1}</Badge>
                  <Badge tone="accent">{effect.type}</Badge>
                  <span className="font-mono text-xs text-ink/40">{effect.delivery}</span>
                  <button
                    type="button"
                    onClick={() => removeEffect(index)}
                    className="ml-auto rounded-lg border border-rose-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-50"
                  >
                    删除
                  </button>
                </header>
                <div className="mt-4 grid gap-4 md:grid-cols-2">
                  <SelectField
                    label="Type"
                    value={effect.type}
                    onChange={(value) =>
                      changeEffectType(
                        index,
                        value as SideEffectDefinition["type"],
                      )
                    }
                    options={SIDE_EFFECT_TYPES.map((type) => ({ value: type, label: type }))}
                  />
                  <SelectField
                    label="Delivery"
                    value={effect.delivery}
                    onChange={(value) =>
                      updateEffect(index, {
                        delivery: value as SideEffectDefinition["delivery"],
                      })
                    }
                    options={DELIVERY_MODES.map((delivery) => ({
                      value: delivery,
                      label: delivery,
                    }))}
                  />
                  {effect.type === "event" ? (
                    <TextField
                      label="Topic"
                      value={effect.topic ?? ""}
                      onChange={(value) => updateEffect(index, { topic: value })}
                      placeholder="refund.approved"
                      mono
                      className="md:col-span-2"
                    />
                  ) : null}
                  {effect.type === "webhook" ? (
                    <TextField
                      label="URL"
                      value={effect.url ?? ""}
                      onChange={(value) => updateEffect(index, { url: value })}
                      placeholder="https://example.com/hooks/refund"
                      mono
                      className="md:col-span-2"
                    />
                  ) : null}
                  {effect.type === "notification" ? (
                    <TextField
                      label="Template"
                      value={effect.template ?? ""}
                      onChange={(value) => updateEffect(index, { template: value })}
                      placeholder="refund-approved"
                      mono
                      className="md:col-span-2"
                    />
                  ) : null}
                  <TextField
                    label="Idempotency key"
                    value={effect.idempotencyKey}
                    onChange={(value) => updateEffect(index, { idempotencyKey: value })}
                    placeholder="$action.id"
                    mono
                    className="md:col-span-2"
                  />
                  <TextField
                    label="Retry max attempts"
                    value={effect.retry?.maxAttempts?.toString() ?? ""}
                    onChange={(value) => {
                      const parsed = value === "" ? undefined : Number(value);
                      updateRetry(index, {
                        maxAttempts:
                          parsed === undefined || Number.isNaN(parsed) ? undefined : parsed,
                      });
                    }}
                    type="number"
                    hint="可选。留空表示不覆盖默认重试策略。"
                  />
                  <TextField
                    label="Retry backoff"
                    value={effect.retry?.backoff ?? ""}
                    onChange={(value) => updateRetry(index, { backoff: value })}
                    placeholder="exponential"
                    hint="可选，例如 fixed 或 exponential。"
                  />
                </div>
                <div className="mt-4">
                  <KeyValueEditor
                    label="Payload"
                    value={effect.payload}
                    onChange={(payload) => updateEffect(index, { payload })}
                    addLabel="添加字段"
                    hint="payload 会作为事件/请求体发送；合法 JSON 会按 JSON 解析。"
                  />
                </div>
              </article>
            ))}
          </div>
        )}
      </Section>
    </>
  );
}
