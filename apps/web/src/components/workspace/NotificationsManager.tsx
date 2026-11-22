"use client";

/**
 * Notification center interactions (P0-5): mark one or all notifications read
 * through the BFF, then refresh the server-rendered page so the bell badge and
 * the list stay in sync.
 */

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiPost } from "@/components/settings/settings-client";
import { Badge, EmptyState, type Tone } from "@/components/ontology/ui";
import { formatDateTime } from "@/lib/format";
import type { Notification } from "@/lib/notifications";

type NotificationsManagerProps = {
  tenantId: string;
  items: Notification[];
  unread: number;
};

const KIND_LABELS: Record<string, string> = {
  "approval.pending": "待审批",
  "approval.approved": "审批通过",
  "approval.rejected": "审批拒绝",
  "approval.cancelled": "审批取消",
  "approval.reminder": "审批临期提醒",
  "approval.escalated": "审批升级",
  "action.failed": "动作失败",
  "sync.failed": "同步失败",
};

function kindTone(kind: string): Tone {
  if (kind === "action.failed" || kind === "sync.failed" || kind === "approval.rejected") {
    return "danger";
  }
  if (kind === "approval.pending" || kind === "approval.reminder") {
    return "warning";
  }
  if (kind === "approval.escalated") {
    return "danger";
  }
  if (kind === "approval.approved") {
    return "success";
  }
  return "neutral";
}

export function NotificationsManager({
  tenantId,
  items: initial,
  unread: initialUnread,
}: NotificationsManagerProps) {
  const timezone = useTimezone();
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [unread, setUnread] = useState(initialUnread);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function markRead(id: string) {
    setBusy(id);
    setError(null);
    const result = await apiPost(`v1/tenants/${tenantId}/notifications/${id}/read`, {});
    if (!result.ok) {
      setError(result.failure.message);
      setBusy(null);
      return;
    }
    setItems((current) =>
      current.map((item) => (item.id === id ? { ...item, readAt: new Date().toISOString() } : item)),
    );
    setUnread((count) => Math.max(0, count - 1));
    setBusy(null);
    router.refresh();
  }

  async function markAllRead() {
    setBusy("all");
    setError(null);
    const result = await apiPost(`v1/tenants/${tenantId}/notifications/read-all`, {});
    if (!result.ok) {
      setError(result.failure.message);
      setBusy(null);
      return;
    }
    setItems((current) =>
      current.map((item) => ({ ...item, readAt: item.readAt ?? new Date().toISOString() })),
    );
    setUnread(0);
    setBusy(null);
    router.refresh();
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink/55">
          {unread > 0 ? (
            <>
              还有 <span className="font-semibold text-rose-600">{unread}</span> 条未读通知
            </>
          ) : (
            "全部已读"
          )}
        </p>
        {unread > 0 ? (
          <button
            type="button"
            onClick={markAllRead}
            disabled={busy === "all"}
            className="rounded-lg border border-ink/15 bg-white px-3 py-1.5 text-xs font-semibold text-ink transition hover:bg-ink/5 disabled:opacity-50"
          >
            全部标为已读
          </button>
        ) : null}
      </div>

      {error ? (
        <p className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {error}
        </p>
      ) : null}

      {items.length === 0 ? (
        <EmptyState
          title="暂无通知"
          description="审批待办、审批结果、动作失败和同步失败都会出现在这里。"
        />
      ) : (
        <div className="overflow-hidden rounded-xl border border-ink/10 bg-white">
          {items.map((item) => {
            const unreadRow = item.readAt === null;
            const title = (
              <span className="flex flex-wrap items-center gap-2">
                <Badge tone={kindTone(item.kind)}>{KIND_LABELS[item.kind] ?? item.kind}</Badge>
                <span className={unreadRow ? "font-semibold text-ink" : "text-ink/70"}>
                  {item.title}
                </span>
              </span>
            );
            return (
              <div
                key={item.id}
                className={`flex flex-wrap items-start gap-3 border-b border-ink/5 px-4 py-3 last:border-0 ${
                  unreadRow ? "bg-accent/[0.03]" : ""
                }`}
              >
                <span
                  className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${
                    unreadRow ? "bg-rose-500" : "bg-ink/15"
                  }`}
                />
                <div className="min-w-0 flex-1">
                  {item.linkPath ? (
                    <Link href={item.linkPath} className="hover:text-accent">
                      {title}
                    </Link>
                  ) : (
                    title
                  )}
                  {item.body ? (
                    <p className="mt-1 text-xs leading-5 text-ink/55">{item.body}</p>
                  ) : null}
                  <p className="mt-1 font-mono text-[0.65rem] text-ink/35">
                    {formatDateTime(item.createdAt, timezone)} · {item.kind}
                  </p>
                </div>
                {unreadRow ? (
                  <button
                    type="button"
                    onClick={() => markRead(item.id)}
                    disabled={busy === item.id}
                    className="shrink-0 rounded-lg border border-ink/10 px-2.5 py-1 text-xs font-semibold text-ink/60 transition hover:bg-ink/5 disabled:opacity-50"
                  >
                    标为已读
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}