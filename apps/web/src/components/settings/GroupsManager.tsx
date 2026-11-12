"use client";

import { useState } from "react";

import type { SettingsGroup, SettingsGroupMember, SettingsMember } from "@/lib/settings";
import { apiDelete, apiPatch, apiPost, apiPut } from "@/components/settings/settings-client";

type GroupsManagerProps = {
  tenantId: string;
  canManage: boolean;
  groups: SettingsGroup[];
  members: SettingsMember[];
};

/**
 * Group administration (E4-T9). Membership is a full-replace PUT per group;
 * group names must be unique per tenant (409 GROUP_NAME_TAKEN surfaces
 * inline). Member rows include the member's tenant role for context.
 */
export function GroupsManager({ tenantId, canManage, groups, members }: GroupsManagerProps) {
  const [list, setList] = useState(groups);
  const [openGroup, setOpenGroup] = useState<string | null>(groups[0]?.id ?? null);
  const [groupMembers, setGroupMembers] = useState<Record<string, SettingsGroupMember[]>>({});
  const [newName, setNewName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function refreshList() {
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/groups`, { cache: "no-store" });
    if (response.ok) {
      setList((await response.json()) as SettingsGroup[]);
    }
  }

  async function loadMembers(groupId: string) {
    const response = await fetch(
      `/api/backend/v1/tenants/${tenantId}/groups/${groupId}/members`,
      { cache: "no-store" },
    );
    if (response.ok) {
      const rows = (await response.json()) as SettingsGroupMember[];
      setGroupMembers((current) => ({ ...current, [groupId]: rows }));
    }
  }

  async function toggleOpen(groupId: string) {
    const next = openGroup === groupId ? null : groupId;
    setOpenGroup(next);
    if (next) {
      await loadMembers(next);
    }
  }

  async function createGroup(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPost(`v1/tenants/${tenantId}/groups`, { name: newName.trim() });
    setBusy(false);
    if (!result.ok) {
      setError(
        result.failure.code === "GROUP_NAME_TAKEN"
          ? "组名已存在，请换一个名称。"
          : `创建失败：${result.failure.message}（${result.failure.code}）`,
      );
      return;
    }
    setNotice(`组 ${newName.trim()} 已创建。`);
    setNewName("");
    await refreshList();
  }

  async function renameGroup(group: SettingsGroup) {
    const next = window.prompt("新的组名", group.name);
    if (!next || next === group.name) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPatch(`v1/tenants/${tenantId}/groups/${group.id}`, { name: next.trim() });
    setBusy(false);
    if (!result.ok) {
      setError(
        result.failure.code === "GROUP_NAME_TAKEN"
          ? "组名已存在，请换一个名称。"
          : `改名失败：${result.failure.message}（${result.failure.code}）`,
      );
      return;
    }
    setNotice("组名已更新；动作审批快照保留历史名称。");
    await refreshList();
  }

  async function deleteGroup(group: SettingsGroup) {
    if (!window.confirm(`删除组 ${group.name}？成员关系将被清理。`)) {
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiDelete(`v1/tenants/${tenantId}/groups/${group.id}`);
    setBusy(false);
    if (!result.ok) {
      setError(`删除失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice(`组 ${group.name} 已删除。`);
    await refreshList();
  }

  async function setMembership(group: SettingsGroup, userId: string, included: boolean) {
    const next = included
      ? [...(groupMembers[group.id]?.map((m) => m.userId) ?? group.memberIds), userId]
      : (groupMembers[group.id]?.map((m) => m.userId) ?? group.memberIds).filter((id) => id !== userId);
    setBusy(true);
    setError(null);
    setNotice(null);
    const result = await apiPut(`v1/tenants/${tenantId}/groups/${group.id}/members`, {
      user_ids: next,
    });
    setBusy(false);
    if (!result.ok) {
      setError(`成员更新失败：${result.failure.message}（${result.failure.code}）`);
      await loadMembers(group.id);
      return;
    }
    await loadMembers(group.id);
    await refreshList();
  }

  return (
    <div className="flex flex-col gap-4">
      {canManage ? (
        <form onSubmit={createGroup} className="flex flex-wrap items-end gap-3 rounded-2xl border border-ink/10 bg-white p-4 shadow-sm">
          <label className="block text-xs font-semibold text-ink/70">
            新组名
            <input
              required
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              className="mt-1 block w-64 rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
          >
            创建组
          </button>
          <p className="text-xs text-ink/50">组用于动作权限（requiredGroups）与审批人圈定。</p>
        </form>
      ) : null}

      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
      ) : null}
      {notice ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{notice}</p>
      ) : null}

      <div className="flex flex-col gap-3">
        {list.map((group) => {
          const isOpen = openGroup === group.id;
          return (
            <div key={group.id} className="rounded-2xl border border-ink/10 bg-white shadow-sm">
              <div className="flex items-center gap-3 px-4 py-3">
                <button type="button" onClick={() => toggleOpen(group.id)} className="text-left">
                  <span className="font-medium">{group.name}</span>
                  <span className="ml-2 text-xs text-ink/50">{group.memberIds.length} 名成员</span>
                </button>
                {canManage ? (
                  <span className="ml-auto flex gap-2">
                    <button
                      type="button"
                      onClick={() => renameGroup(group)}
                      disabled={busy}
                      className="rounded-lg border border-ink/15 px-3 py-1 text-xs font-medium text-ink/70 hover:bg-ink/5 disabled:opacity-50"
                    >
                      改名
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteGroup(group)}
                      disabled={busy}
                      className="rounded-lg border border-red-200 px-3 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                    >
                      删除
                    </button>
                  </span>
                ) : null}
              </div>
              {isOpen ? (
                <div className="border-t border-ink/10 px-4 py-3">
                  <p className="text-xs font-semibold text-ink/70">
                    组成员（{canManage ? "勾选即全量替换" : "只读"}）
                  </p>
                  <ul className="mt-2 grid gap-2 sm:grid-cols-2">
                    {members
                      .filter((member) => member.membershipStatus === "active")
                      .map((member) => {
                        const current = groupMembers[group.id];
                        const included = current
                          ? current.some((row) => row.userId === member.userId)
                          : group.memberIds.includes(member.userId);
                        return (
                          <li key={member.userId}>
                            <label className="flex items-center gap-2 text-sm">
                              <input
                                type="checkbox"
                                disabled={busy || !canManage}
                                checked={included}
                                onChange={(event) => setMembership(group, member.userId, event.target.checked)}
                              />
                              <span>
                                {member.displayName ?? member.email}
                                <span className="ml-1 text-xs text-ink/40">({member.role})</span>
                              </span>
                            </label>
                          </li>
                        );
                      })}
                  </ul>
                </div>
              ) : null}
            </div>
          );
        })}
        {list.length === 0 ? (
          <p className="rounded-2xl border border-ink/10 bg-white px-4 py-6 text-center text-sm text-ink/50 shadow-sm">
            还没有组。创建一个组来圈定动作权限与审批人。
          </p>
        ) : null}
      </div>
    </div>
  );
}
