"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { createObjectSet, deleteObjectSet, isApiError } from "@/lib/api";
import type { ObjectSetFilter, ObjectSetSort } from "@/lib/api";
import { getDevContext, ontologyBasePath } from "@/lib/ontology";

const OPERATORS = new Set(["eq", "neq", "in", "contains", "gt", "lt"]);
const DIRECTIONS = new Set(["asc", "desc"]);

export async function saveObjectViewAction(formData: FormData): Promise<void> {
  const tenant = text(formData, "tenant");
  const project = text(formData, "project");
  const objectType = text(formData, "objectType");
  const displayName = text(formData, "displayName").trim();
  const description = text(formData, "description").trim();
  const redirectTo = safeRedirect(text(formData, "redirectTo"));

  const context = await getDevContext(tenant, project);
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);

  if (!displayName) {
    redirect(withError(redirectTo, "请输入视图名称。"));
  }

  try {
    await createObjectSet(context.project.id, {
      displayName,
      description: description || null,
      objectType,
      definition: {
        query: text(formData, "query").trim(),
        filters: formData
          .getAll("filter")
          .map((value) => parseFilter(String(value)))
          .filter((value): value is ObjectSetFilter => value !== null),
        sorts: formData
          .getAll("sort")
          .map((value) => parseSort(String(value)))
          .filter((value): value is ObjectSetSort => value !== null),
        columns: text(formData, "columns")
          .split(",")
          .map((value) => value.trim())
          .filter(Boolean),
      },
    });
  } catch (error) {
    redirect(withError(redirectTo, errorMessage(error)));
  }

  revalidatePath(`${basePath}/data/${encodeURIComponent(objectType)}`, "page");
  redirect(redirectTo);
}

export async function deleteObjectViewAction(formData: FormData): Promise<void> {
  const tenant = text(formData, "tenant");
  const project = text(formData, "project");
  const objectSetId = text(formData, "objectSetId");
  const revision = Number.parseInt(text(formData, "revision"), 10);
  const redirectTo = safeRedirect(text(formData, "redirectTo"));

  const context = await getDevContext(tenant, project);

  try {
    await deleteObjectSet(context.project.id, objectSetId, revision);
  } catch (error) {
    redirect(withError(redirectTo, errorMessage(error)));
  }

  const objectType = text(formData, "objectType");
  const basePath = ontologyBasePath(context.tenant.slug, context.project.slug);
  revalidatePath(`${basePath}/data/${encodeURIComponent(objectType)}`, "page");
  redirect(redirectTo);
}

function parseFilter(raw: string): ObjectSetFilter | null {
  const parts = raw.split(":");
  if (parts.length < 3) {
    return null;
  }
  const [property, operator, ...rest] = parts;
  if (!property || !OPERATORS.has(operator)) {
    return null;
  }
  return {
    property,
    operator: operator as ObjectSetFilter["operator"],
    value: rest.join(":"),
  };
}

function parseSort(raw: string): ObjectSetSort | null {
  const [property, direction] = raw.split(":");
  if (!property || !DIRECTIONS.has(direction)) {
    return null;
  }
  return { property, direction: direction as ObjectSetSort["direction"] };
}

function text(formData: FormData, key: string): string {
  const value = formData.get(key);
  return typeof value === "string" ? value : "";
}

function safeRedirect(value: string): string {
  return value.startsWith("/") ? value : "/";
}

function withError(path: string, message: string): string {
  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}savedViewError=${encodeURIComponent(message)}`;
}

function errorMessage(error: unknown): string {
  if (isApiError(error)) {
    return error.message;
  }
  return "保存视图失败，请稍后重试。";
}
