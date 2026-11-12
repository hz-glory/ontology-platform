"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

/**
 * Logout control for the workspace header (E4-T8).
 *
 * Revokes the backend session via the auth BFF, which also clears the
 * httpOnly cookie pair, then hard-navigates to the login page.
 */
export function LogoutButton({ label = "退出登录" }: { label?: string }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function logout() {
    setBusy(true);
    try {
      await fetch("/api/auth/logout", { method: "POST", body: "{}" });
    } catch {
      // Cookie clearing is best-effort; the backend session may already be gone.
    }
    router.replace("/login");
    router.refresh();
  }

  return (
    <button
      type="button"
      onClick={logout}
      disabled={busy}
      className="rounded-full border border-white/20 px-3 py-1 text-xs font-medium text-white/70 transition hover:bg-white/10 hover:text-white disabled:opacity-50"
    >
      {busy ? "退出中…" : label}
    </button>
  );
}
