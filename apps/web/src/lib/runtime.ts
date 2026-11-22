import { cache } from "react";

import { fetchApiHealth } from "@/lib/api";
import { authEnforced } from "@/lib/session";

export type RuntimeInfo = {
  /** Backend version reported by ``/healthz``; ``unknown`` when unreachable. */
  version: string;
  /** Deployment environment reported by the API (development/test/production). */
  environment: string;
  /** API health as seen from the web process. */
  apiStatus: "ok" | "error" | "unreachable";
  /** Whether this web process enforces session authentication. */
  authEnforced: boolean;
};

/**
 * Runtime facts for environment badges and the settings status panel (P0-8).
 *
 * ``cache`` keeps a single health probe per request even when the layout and a
 * page both render the badge. Authentication state is derived from the same
 * ``AUTH_ENFORCE`` / ``AUTH_MODE`` switch the middleware uses, so the UI can
 * never claim "development" while routes are protected.
 */
export const getRuntimeInfo = cache(async (): Promise<RuntimeInfo> => {
  const health = await fetchApiHealth();
  return {
    version: health.version?.trim() || "unknown",
    environment: health.environment?.trim() || "unknown",
    apiStatus: health.status,
    authEnforced: authEnforced(),
  };
});
