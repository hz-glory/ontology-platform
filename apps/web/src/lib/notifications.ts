/**
 * Server-side notification reads (P0-5).
 *
 * The bell badge and the notification center use the same tenant endpoint so
 * the unread count and the list cannot disagree. Reads go through
 * ``settingsGet`` to carry the session bearer when auth is enforced.
 */

import { cache } from "react";

import { settingsGet } from "@/lib/settings";

export type Notification = {
  id: string;
  tenantId: string;
  projectId: string | null;
  kind: string;
  title: string;
  body: string | null;
  resourceType: string | null;
  resourceId: string | null;
  linkPath: string | null;
  metadata: Record<string, unknown> | null;
  readAt: string | null;
  createdAt: string;
};

export type NotificationPage = {
  items: Notification[];
  total: number;
  unread: number;
  limit: number;
  offset: number;
};

/** Unread count for the workspace bell; null when the API cannot answer. */
export const unreadNotificationCount = cache(
  async (tenantId: string): Promise<number | null> => {
    try {
      const page = await settingsGet<NotificationPage>(
        `/api/v1/tenants/${tenantId}/notifications?unreadOnly=true&limit=1`,
      );
      return page.unread;
    } catch {
      return null;
    }
  },
);

export const listNotifications = cache(
  async (tenantId: string, query: string): Promise<NotificationPage> => {
    const suffix = query ? `?${query}` : "";
    return settingsGet<NotificationPage>(
      `/api/v1/tenants/${tenantId}/notifications${suffix}`,
    );
  },
);
