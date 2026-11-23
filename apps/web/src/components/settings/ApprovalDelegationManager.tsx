"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { apiDelete, apiPost } from "@/components/settings/settings-client";
import type { ApprovalDelegation, SettingsMember } from "@/lib/settings";

type DelegationManagerProps = {
  tenantId: string;
  currentUserId: string;
  delegations: ApprovalDelegation[];
  members: SettingsMember[];
};

const DELEGABLE_ROLES = new Set(["owner", "admin", "builder", "operator"]);

function toIso(value: string): string | null {
  if (!value) {
    return null;
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

function formatUtc(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toISOString().replace("T", " ").slice(0, 16);
}

/** Self-service approval delegation: nominate a delegate for a bounded window. */
export function ApprovalDelegationManager({
  tenantId,
  currentUserId,
  delegations: initial,
  members,
}: DelegationManagerProps) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [delegateId, setDelegateId] = useState("");
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const candidates = members.filter(
    (member) =>
      member.userId !== currentUserId &&
      member.membershipStatus === "active" &&
      member.status === "active" &&
      DELEGABLE_ROLES.has(member.role),
  );

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await apiPost(`v1/tenants/${tenantId}/approval-delegations`, {
      toUserId: delegateId,
      startsAt: toIso(startsAt),
      endsAt: toIso(endsAt),
      reason: reason.trim() || undefined,
    });
    setBusy(false);
    if (!result.ok) {
      setError(`创建失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setDelegateId("");
    setStartsAt("");
    setEndsAt("");
    setReason("");
    setMessage("审批委托已创建。");
    router.refresh();
  }

  async function revoke(id: string) {
    setBusy(true);
    setError(null);
    setMessage(null);
    const result = await apiDelete(`v1/tenants/${tenantId}/approval-delegations/${id}`);
    setBusy(false);
    if (!result.ok) {
      setError(`撤销失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setItems((current) =>
      current.map((item) => (item.id === id ? { ...item, revokedAt: new Date().toISOString() } : item)),
    );
    setMessage("委托已撤销。");
    router.refresh();
  }

  return (
    <section className="mt-6 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold">审批委托</h2>
      <p className="mt-1 text-xs leading-5 text-ink/50">
        在休假或出差期间把审批权临时交给同一租户的其他 operator+ 成员。委托只转移审批决策权，不转移租户角色或数据权限；每次代理决策都会记录被代理人。
      </p>

      {message ? <p className="mt-3 text-xs text-emerald-700">{message}</p> : null}
      {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}

      <form onSubmit={create} className="mt-4 grid gap-3 md:grid-cols-2">
        <label className="text-xs text-ink/60">
          代理人
          <select
            value={delegateId}
            onChange={(event) => setDelegateId(event.target.value)}
            required
            className="mt-1 w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm text-ink"
          >
            <option value="">选择成员</option>
            {candidates.map((member) => (
              <option key={member.userId} value={member.userId}>
                {member.displayName || member.email}（{member.role}）
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-ink/60">
          原因（可选）
          <input
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            maxLength={512}
            placeholder="例如：休假期间由代理人处理"
            className="mt-1 w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm text-ink"
          />
        </label>
        <label className="text-xs text-ink/60">
          生效时间（留空表示立即）
          <input
            type="datetime-local"
            value={startsAt}
            onChange={(event) => setStartsAt(event.target.value)}
            className="mt-1 w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm text-ink"
          />
        </label>
        <label className="text-xs text-ink/60">
          结束时间
          <input
            type="datetime-local"
            value={endsAt}
            onChange={(event) => setEndsAt(event.target.value)}
            required
            className="mt-1 w-full rounded-lg border border-ink/10 bg-white px-3 py-2 text-sm text-ink"
          />
        </label>
        <button
          type="submit"
          disabled={busy || !delegateId || !endsAt}
          className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40 md:col-span-2"
        >
          {busy ? "处理中…" : "创建委托"}
        </button>
      </form>

      <div className="mt-6 space-y-2">
        {items.length === 0 ? (
          <p className="text-xs text-ink/45">还没有审批委托。</p>
        ) : (
          items.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-ink/10 px-4 py-3 text-xs"
            >
              <div>
                <p className="font-semibold text-ink">
                  {item.fromEmail} → {item.toEmail}
                  <span
                    className={`ml-2 rounded-full px-2 py-0.5 text-[11px] ${
                      item.revokedAt
                        ? "bg-ink/5 text-ink/45"
                        : item.active
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-amber-50 text-amber-800"
                    }`}
                  >
                    {item.revokedAt ? "已撤销" : item.active ? "生效中" : "待生效/已过期"}
                  </span>
                </p>
                <p className="mt-1 text-ink/50">
                  {formatUtc(item.startsAt)} — {formatUtc(item.endsAt)} UTC
                  {item.reason ? ` · ${item.reason}` : ""}
                </p>
              </div>
              {!item.revokedAt ? (
                <button
                  type="button"
                  onClick={() => revoke(item.id)}
                  disabled={busy}
                  className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 font-semibold text-rose-700 disabled:opacity-40"
                >
                  撤销
                </button>
              ) : null}
            </div>
          ))
        )}
      </div>
    </section>
  );
}
