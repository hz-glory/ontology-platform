"use client";

import { useState } from "react";

import type { SettingsMember } from "@/lib/settings";
import { apiDelete, apiPatch, apiPost } from "@/components/settings/settings-client";

const ROLES = ["owner", "admin", "builder", "operator", "viewer", "auditor"] as const;

const roleBadge: Record<string, string> = {
  owner: "bg-emerald-100 text-emerald-700",
  admin: "bg-amber-100 text-amber-700",
  builder: "bg-sky-100 text-sky-700",
  operator: "bg-indigo-100 text-indigo-700",
  viewer: "bg-ink/5 text-ink/60",
  auditor: "bg-ink/5 text-ink/60",
};

type MembersManagerProps = {
  tenantId: string;
  role: string;
  canManage: boolean;
  members: SettingsMember[];
};

/**
 * Member administration (E4-T9). Owner-only rows are protected server-side:
 * removing or demoting the last owner returns 409, rendered as the inline
 * hint below.
 */
export function MembersManager({ tenantId, role, canManage, members }: MembersManagerProps) {
  const [roster, setRoster] = useState(members);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<string>("viewer");

  const owners = roster.filter((member) => member.role === "owner" && member.membershipStatus === "active");
  const isLastOwner = (member: SettingsMember) =>
    member.role === "owner" && owners.length <= 1;

  async function refresh() {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/members`, { cache: "no-store" });
    if (response.ok) {
      setRoster((await response.json()) as SettingsMember[]);
    }
  }

  async function invite(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPost(`v1/tenants/${tenantId}/members/invite`, {
      email: inviteEmail.trim(),
      role: inviteRole,
    });
    setBusy(false);
    if (!result.ok) {
      setError(`邀请失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice(`邀请已发送至 ${inviteEmail.trim()}（邀请链接 7 天有效）。`);
    setInviteEmail("");
  }

  async function changeRole(member: SettingsMember, nextRole: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPatch(`v1/tenants/${tenantId}/members/${member.userId}`, {
      role: nextRole,
    });
    setBusy(false);
    if (!result.ok) {
      setError(`角色变更失败：${result.failure.message}（${result.failure.code}）`);
      await refresh();
      return;
    }
    setNotice(`${member.email} 的角色已更新为 ${nextRole}，立即生效。`);
    await refresh();
  }

  async function remove(member: SettingsMember) {
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiDelete(`v1/tenants/${tenantId}/members/${member.userId}`);
    setBusy(false);
    if (!result.ok) {
      setError(`移除失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice(`${member.email} 已移除，其在该租户下的全部会话已撤销。`);
    await refresh();
  }

  return (
    <div className="flex flex-col gap-4">
      {canManage ? (
        <form onSubmit={invite} className="flex flex-wrap items-end gap-3 rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
          <label className="block text-xs font-semibold text-ink/70">
            邀请邮箱
            <input
              type="email"
              required
              value={inviteEmail}
              onChange={(event) => setInviteEmail(event.target.value)}
              className="mt-1 block w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <label className="block text-xs font-semibold text-ink/70">
            角色
            <select
              value={inviteRole}
              onChange={(event) => setInviteRole(event.target.value)}
              className="mt-1 block w-40 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent"
            >
              {ROLES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
          >
            邀请成员
          </button>
        </form>
      ) : null}

      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
      ) : null}
      {notice ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{notice}</p>
      ) : null}

      <div className="overflow-x-auto rounded-2xl border border-ink/10 bg-white shadow-sm">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-ink/10 bg-ink/5 text-xs uppercase tracking-wide text-ink/50">
            <tr>
              <th className="px-4 py-3">成员</th>
              <th className="px-4 py-3">角色</th>
              <th className="px-4 py-3">状态</th>
              <th className="px-4 py-3">最近活跃</th>
              {canManage ? <th className="px-4 py-3 text-right">操作</th> : null}
            </tr>
          </thead>
          <tbody>
            {roster.map((member) => (
              <tr key={member.userId} className="border-b border-ink/5 last:border-0">
                <td className="px-4 py-3">
                  <div className="font-medium">{member.displayName ?? member.email}</div>
                  <div className="text-xs text-ink/50">{member.email}</div>
                </td>
                <td className="px-4 py-3">
                  {canManage && member.membershipStatus === "active" ? (
                    <select
                      value={member.role}
                      disabled={busy || (role === "admin" && member.role === "owner")}
                      onChange={(event) => changeRole(member, event.target.value)}
                      className="rounded-lg border border-ink/15 px-2 py-1 text-xs"
                    >
                      {ROLES.map((item) => (
                        <option key={item} value={item}>
                          {item}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${roleBadge[member.role] ?? "bg-ink/5 text-ink/60"}`}>
                      {member.role}
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 text-xs">
                  {member.membershipStatus}
                  {member.status === "pending_verification" ? " · 待验证邮箱" : ""}
                </td>
                <td className="px-4 py-3 text-xs text-ink/50">
                  {member.lastSeenAt ? new Date(member.lastSeenAt).toLocaleString() : "—"}
                </td>
                {canManage ? (
                  <td className="px-4 py-3 text-right">
                    <button
                      type="button"
                      disabled={busy || isLastOwner(member) || member.membershipStatus !== "active"}
                      onClick={() => remove(member)}
                      title={isLastOwner(member) ? "至少保留一个 owner，且 owner 不能移除自己" : undefined}
                      className="rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                      移除
                    </button>
                    {isLastOwner(member) ? (
                      <div className="mt-1 text-[10px] text-ink/40">最后 owner 不可移除</div>
                    ) : null}
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!canManage ? (
        <p className="text-xs text-ink/50">
          当前角色（{role}）为只读：成员管理需要 owner/admin。
        </p>
      ) : null}
    </div>
  );
}
