import type { ReactNode } from "react";

import { TimezoneProvider } from "@/components/workspace/TimezoneProvider";
import { getTenantTimezone } from "@/lib/timezone";

export default async function TenantLayout({
  children,
  params,
}: {
  children: ReactNode;
  params: Promise<{ tenant: string }>;
}) {
  const { tenant } = await params;
  const timezone = await getTenantTimezone(tenant);
  return <TimezoneProvider timezone={timezone}>{children}</TimezoneProvider>;
}
