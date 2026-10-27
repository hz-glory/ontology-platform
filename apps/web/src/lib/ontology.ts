import { cache } from "react";

import {
  fetchActionTypes,
  fetchDevContext,
  fetchLinkTypes,
  fetchObjectTypes,
  fetchVersions,
  isApiError,
} from "@/lib/api";
import type {
  ActionTypeIndex,
  LinkTypeIndex,
  ObjectTypeIndex,
  VersionSummary,
} from "@/lib/api";

export const SEED_TENANT_SLUG = "acme";
export const SEED_PROJECT_SLUG = "retail-supply-chain";

export const getDevContext = cache(fetchDevContext);

export const getObjectTypes = cache(async (projectId: string): Promise<ObjectTypeIndex[]> => {
  return (await fetchObjectTypes(projectId)).objectTypes;
});

export const getLinkTypes = cache(async (projectId: string): Promise<LinkTypeIndex[]> => {
  return (await fetchLinkTypes(projectId)).linkTypes;
});

export const getActionTypes = cache(async (projectId: string): Promise<ActionTypeIndex[]> => {
  return (await fetchActionTypes(projectId)).actionTypes;
});

export const getVersions = cache(async (projectId: string): Promise<VersionSummary[]> => {
  return (await fetchVersions(projectId)).versions;
});

export function ontologyBasePath(tenantSlug: string, projectSlug: string): string {
  return `/w/${encodeURIComponent(tenantSlug)}/p/${encodeURIComponent(projectSlug)}/ontology`;
}

export function findVersion(
  versions: VersionSummary[],
  status: string,
): VersionSummary | null {
  return versions.find((version) => version.status === status) ?? null;
}

export async function loadPublishedObjectTypes(projectId: string): Promise<ObjectTypeIndex[]> {
  try {
    return await getObjectTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export async function loadPublishedLinkTypes(projectId: string): Promise<LinkTypeIndex[]> {
  try {
    return await getLinkTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export async function loadPublishedActionTypes(projectId: string): Promise<ActionTypeIndex[]> {
  try {
    return await getActionTypes(projectId);
  } catch (error) {
    if (isApiError(error, "ONTOLOGY_NOT_PUBLISHED")) {
      return [];
    }
    throw error;
  }
}

export const SEED_ONTOLOGY_PATH = ontologyBasePath(SEED_TENANT_SLUG, SEED_PROJECT_SLUG);
export const SEED_EDITOR_PATH = `${SEED_ONTOLOGY_PATH}/editor`;
