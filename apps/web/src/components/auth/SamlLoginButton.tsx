"use client";

import { useState } from "react";

import { apiPublicBaseUrl } from "@/lib/api";

/** SP-initiated SAML login: the tenant slug selects the configured IdP. */
export function SamlLoginButton() {
  const [tenant, setTenant] = useState("");

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!tenant.trim()) return;
    window.location.href = `${apiPublicBaseUrl().replace(/\/$/, "")}/api/v1/auth/saml/authorize?tenant=${encodeURIComponent(
      tenant.trim(),
    )}`;
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2">
      <label className="text-xs text-ink/50" htmlFor="saml-tenant">
        企业租户标识（SAML）
      </label>
      <div className="flex gap-2">
        <input
          id="saml-tenant"
          value={tenant}
          onChange={(event) => setTenant(event.target.value)}
          placeholder="acme"
          className="min-w-0 flex-1 rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm"
        />
        <button
          type="submit"
          disabled={!tenant.trim()}
          className="rounded-lg border border-ink/15 px-3 py-2 text-sm font-semibold text-ink transition hover:bg-ink/5 disabled:opacity-40"
        >
          企业 SSO
        </button>
      </div>
    </form>
  );
}
