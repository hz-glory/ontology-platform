import type { OntologyDiff, ValidationResult } from "@/lib/api";

export type EditorIntent = "save" | "validate" | "diff" | "publish" | "discard" | "reload";

export type EditorRequest = {
  tenant: string;
  project: string;
  revision: number;
  yaml: string;
};

export type ReloadRequest = {
  tenant: string;
  project: string;
};

export type EditorActionResult = {
  ok: boolean;
  intent: EditorIntent;
  message: string;
  code?: string;
  requestId?: string;
  details?: unknown[];
  status?: number;
  revision?: number;
  version?: number;
  updatedAt?: string;
  yaml?: string;
  savedYaml?: string;
  validation?: ValidationResult;
  diff?: OntologyDiff;
  conflict?: boolean;
  emptyDraft?: boolean;
  publishedVersion?: number;
};
