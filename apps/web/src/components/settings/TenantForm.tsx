"use client";

import { useState } from "react";

import { apiPatch } from "@/components/settings/settings-client";

type TenantFormProps = {
  tenantId: string;
  name: string;
  slug: string;
  timezone: string;
  locale: string;
  canManage: boolean;
};

/**
 * Tenant profile form (E4-T9). Slug/timezone/locale are display-only in MVP:
 * the PATCH contract only accepts ``name`` (server rejects the rest).
 */
export function TenantForm({ tenantId, name, slug, timezone, locale, canManage }: TenantFormProps) {
  const [value, setValue] = useState(name);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setSaved(null);
    const result = await apiPatch(`v1/tenants/${tenantId}`, { name: value.trim() });
    setBusy(false);
    if (!result.ok) {
      setError(`保存失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setSaved("租户信息已更新。");
  }

  return (
    <form onSubmit={submit} className="flex max-w-xl flex-col gap-4 rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <label className="block text-xs font-semibold text-ink/70">
        组织名称
        <input
          value={value}
          disabled={!canManage}
          onChange={(event) => setValue(event.target.value)}
          className="mt-1 block w-full rounded-lg border border-ink/15 px-3 py-2 text-sm outline-none focus:border-accent focus:ring-2 focus:ring-accent/20 disabled:bg-ink/5"
        />
      </label>
      <div className="grid gap-4 text-xs text-ink/60 sm:grid-cols-3">
        <div>
          <p className="font-semibold text-ink/70">slug</p>
          <p className="mt-1">{slug}</p>
        </div>
        <div>
          <p className="font-semibold text-ink/70">时区</p>
          <p className="mt-1">{timezone}</p>
        </div>
        <div>
          <p className="font-semibold text-ink/70">语言</p>
          <p className="mt-1">{locale}</p>
        </div>
      </div>
      {error ? (
        <p className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs leading-5 text-red-700">{error}</p>
      ) : null}
      {saved ? (
        <p className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs leading-5 text-emerald-700">{saved}</p>
      ) : null}
      {canManage ? (
        <button
          type="submit"
          disabled={busy}
          className="w-fit rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white transition hover:bg-ink/85 disabled:opacity-50"
        >
          保存
        </button>
      ) : (
        <p className="text-xs text-ink/50">当前角色（只读）不能修改租户信息。</p>
      )}
    </form>
  );
}
