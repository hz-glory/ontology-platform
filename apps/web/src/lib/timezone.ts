import { cache } from "react";

import { getSettingsTenant } from "@/lib/settings";

/** Tenant IANA timezone for server-rendered timestamps (P0-7). */
export const getTenantTimezone = cache(async (tenantSlug: string): Promise<string> => {
  try {
    const tenant = await getSettingsTenant(tenantSlug);
    return tenant.timezone || "UTC";
  } catch {
    return "UTC";
  }
});
