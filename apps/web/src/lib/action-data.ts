import type {
  ActionExecution,
  ActionParameter,
  ActionTarget,
  DataType,
} from "@/lib/api";
import {
  inputKindFor,
  resolveDataType,
} from "@/lib/object-data";
import type { FieldInputKind, SharedPropertyType } from "@/lib/object-data";

export type ActionField = {
  name: string;
  label: string;
  description?: string;
  required: boolean;
  multiple: boolean;
  dataType?: DataType;
  resolvedType?: DataType;
  inputKind: FieldInputKind;
  values: string[];
  isTarget: boolean;
};

export type ActionIssue = {
  path?: string;
  code?: string;
  message?: string;
  [key: string]: unknown;
};

export type ActionRequestResult<T> =
  | { ok: true; data: T }
  | {
      ok: false;
      code: string;
      message: string;
      details: ActionIssue[];
      requestId?: string;
    };

export function actionFields(
  parameters: ActionParameter[],
  sharedTypes: SharedPropertyType[],
  targetParameter: string | null,
): ActionField[] {
  return parameters.map((parameter) => {
    const resolvedType = resolveDataType(parameter.dataType, sharedTypes);
    return {
      name: parameter.name,
      label: parameter.displayName ?? parameter.name,
      description: parameter.description,
      required: Boolean(parameter.required),
      multiple: Boolean(parameter.multiple),
      dataType: parameter.dataType,
      resolvedType,
      inputKind: inputKindFor(resolvedType),
      values: resolvedType?.values ?? [],
      isTarget: parameter.name === targetParameter,
    };
  });
}

export function initialActionValues(fields: ActionField[]): Record<string, string> {
  const values: Record<string, string> = {};
  for (const field of fields) {
    values[field.name] = "";
  }
  return values;
}

export function parseActionParameters(
  fields: ActionField[],
  values: Record<string, string>,
  target: ActionTarget | null,
): { ok: true; parameters: Record<string, unknown> } | { ok: false; errors: Record<string, string> } {
  const parameters: Record<string, unknown> = {};
  const errors: Record<string, string> = {};

  for (const field of fields) {
    if (field.isTarget) {
      if (target) {
        parameters[field.name] = {
          objectType: target.objectType,
          primaryKey: target.primaryKey,
        };
      } else {
        errors[field.name] = "缺少目标对象";
      }
      continue;
    }

    const raw = (values[field.name] ?? "").trim();
    if (raw === "") {
      if (field.required) {
        errors[field.name] = "必填参数";
      }
      continue;
    }

    if (field.multiple) {
      try {
        const parsed = JSON.parse(raw);
        if (!Array.isArray(parsed)) {
          errors[field.name] = "多个值需要 JSON 数组";
          continue;
        }
        parameters[field.name] = parsed;
      } catch {
        errors[field.name] = "JSON 数组格式不正确";
      }
      continue;
    }

    switch (field.inputKind) {
      case "integer": {
        const parsed = Number(raw);
        if (!Number.isInteger(parsed)) {
          errors[field.name] = "请输入整数";
        } else {
          parameters[field.name] = parsed;
        }
        break;
      }
      case "number": {
        const parsed = Number(raw);
        if (!Number.isFinite(parsed)) {
          errors[field.name] = "请输入有效数字";
        } else {
          parameters[field.name] = parsed;
        }
        break;
      }
      case "boolean":
        parameters[field.name] = raw === "true";
        break;
      case "timestamp": {
        const parsed = new Date(raw);
        if (Number.isNaN(parsed.getTime())) {
          errors[field.name] = "请输入有效时间";
        } else {
          parameters[field.name] = parsed.toISOString();
        }
        break;
      }
      case "json": {
        try {
          parameters[field.name] = JSON.parse(raw);
        } catch {
          errors[field.name] = "JSON 格式不正确";
        }
        break;
      }
      default:
        parameters[field.name] = raw;
    }
  }

  return Object.keys(errors).length > 0 ? { ok: false, errors } : { ok: true, parameters };
}

export function actionIssueErrors(details: ActionIssue[]): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const detail of details) {
    if (typeof detail.path !== "string" || !detail.path.startsWith("parameters.")) {
      continue;
    }
    const name = detail.path.slice("parameters.".length).split(".")[0].split("[")[0];
    if (name) {
      errors[name] = detail.message ?? detail.code ?? "参数校验失败";
    }
  }
  return errors;
}

export function executionSummary(execution: ActionExecution): string {
  if (execution.error) {
    const code = execution.error.code;
    return typeof code === "string" ? code : "执行失败";
  }
  const result = execution.result;
  if (!result) {
    return execution.status === "pending_approval" ? "等待审批" : "—";
  }
  const rules = Array.isArray(result.rules) ? result.rules.length : 0;
  const effects = Array.isArray(result.sideEffects) ? result.sideEffects.length : 0;
  const parts = [`${rules} 条规则`];
  if (effects > 0) {
    parts.push(`${effects} 条副作用`);
  }
  return parts.join(" · ");
}
