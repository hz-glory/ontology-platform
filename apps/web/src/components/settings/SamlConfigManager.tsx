"use client";

import { useEffect, useState } from "react";

import { apiDelete, apiPut } from "@/components/settings/settings-client";
import type { SamlConfig } from "@/lib/settings";

/** Tenant SAML IdP configuration (P1-7c). */
export function SamlConfigManager({ tenantId }: { tenantId: string }) {
  const [config, setConfig] = useState<SamlConfig | null>(null);
  const [form, setForm] = useState({
    entity_id: "",
    sso_url: "",
    idp_entity_id: "",
    certificate_pem: "",
    attribute_map: '{"email":"","role":"","displayName":""}',
    default_role: "viewer",
    enabled: true,
  });
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void (async () => {
      const response = await fetch(`/api/backend/v1/tenants/${tenantId}/saml-config`, {
        cache: "no-store",
      });
      if (!response.ok) return;
      const value = (await response.json()) as SamlConfig;
      setConfig(value);
      setForm((current) => ({
        ...current,
        entity_id: value.entityId,
        sso_url: value.ssoUrl,
        idp_entity_id: value.idpEntityId,
        attribute_map: JSON.stringify(value.attributeMap, null, 2),
        default_role: value.defaultRole,
        enabled: value.enabled,
      }));
    })();
  }, [tenantId]);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    let attributeMap: Record<string, string>;
    try {
      const parsed = JSON.parse(form.attribute_map) as Record<string, string>;
      attributeMap = parsed;
    } catch {
      setBusy(false);
      setError("属性映射必须是 JSON 对象");
      return;
    }
    const result = await apiPut(
      `v1/tenants/${tenantId}/saml-config`,
      {
        ...form,
        attribute_map: attributeMap,
      },
    );
    setBusy(false);
    if (!result.ok) {
      setError(`保存失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setNotice("SAML 配置已保存。");
    const response = await fetch(`/api/backend/v1/tenants/${tenantId}/saml-config`, {
      cache: "no-store",
    });
    if (response.ok) setConfig((await response.json()) as SamlConfig);
  }

  async function disable() {
    setBusy(true);
    const result = await apiDelete(`v1/tenants/${tenantId}/saml-config`);
    setBusy(false);
    if (!result.ok) {
      setError(`停用失败：${result.failure.message}（${result.failure.code}）`);
      return;
    }
    setConfig(null);
    setNotice("SAML SSO 已停用。");
  }

  return (
    <section className="mt-6 rounded-2xl border border-ink/10 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">SAML SSO 配置</h2>
          <p className="mt-1 text-xs leading-5 text-ink/50">
            配置租户 IdP 的实体 ID、登录 URL、签名证书与属性映射；登录后按角色 JIT 创建或更新成员。
          </p>
        </div>
        {config ? (
          <span className="rounded-full bg-ink/5 px-3 py-1 text-xs text-ink/60">
            证书 {config.certificateFingerprint.slice(0, 16)}…
          </span>
        ) : null}
      </div>
      {error ? <p className="mt-3 text-xs text-rose-700">{error}</p> : null}
      {notice ? <p className="mt-3 text-xs text-emerald-700">{notice}</p> : null}
      <form onSubmit={save} className="mt-4 grid gap-4 md:grid-cols-2">
        <label className="text-xs text-ink/60">
          SP 实体 ID
          <input
            value={form.entity_id}
            onChange={(event) => setForm({ ...form, entity_id: event.target.value })}
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-ink/60">
          IdP SSO URL
          <input
            value={form.sso_url}
            onChange={(event) => setForm({ ...form, sso_url: event.target.value })}
            placeholder="https://idp.example.com/sso"
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-ink/60">
          IdP 实体 ID
          <input
            value={form.idp_entity_id}
            onChange={(event) => setForm({ ...form, idp_entity_id: event.target.value })}
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
          />
        </label>
        <label className="text-xs text-ink/60">
          默认租户角色
          <select
            value={form.default_role}
            onChange={(event) => setForm({ ...form, default_role: event.target.value })}
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 text-sm"
          >
            {["viewer", "operator", "builder", "auditor", "admin", "owner"].map((role) => (
              <option key={role} value={role}>
                {role}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-ink/60 md:col-span-2">
          属性映射（JSON：email / role / displayName → SAML Attribute Name）
          <textarea
            value={form.attribute_map}
            onChange={(event) => setForm({ ...form, attribute_map: event.target.value })}
            rows={4}
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 font-mono text-xs"
          />
        </label>
        <label className="text-xs text-ink/60 md:col-span-2">
          IdP 签名证书（PEM）
          <textarea
            value={form.certificate_pem}
            onChange={(event) => setForm({ ...form, certificate_pem: event.target.value })}
            rows={6}
            placeholder="-----BEGIN CERTIFICATE-----"
            className="mt-1 w-full rounded-lg border border-ink/10 px-3 py-2 font-mono text-xs"
          />
        </label>
        <label className="flex items-center gap-2 text-xs text-ink/60 md:col-span-2">
          <input
            type="checkbox"
            checked={form.enabled}
            onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
          />
          启用 SAML SSO
        </label>
        <div className="flex gap-2 md:col-span-2">
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-ink px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            {busy ? "保存中…" : "保存配置"}
          </button>
          {config ? (
            <button
              type="button"
              onClick={() => void disable()}
              disabled={busy}
              className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2 text-sm font-semibold text-rose-700 disabled:opacity-40"
            >
              停用
            </button>
          ) : null}
        </div>
      </form>
    </section>
  );
}
