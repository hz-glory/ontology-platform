import { fetchSessionMe } from "@/lib/session-context";

const SCOPE_LABELS: Record<string, string> = {
  "project:read": "项目只读",
  "ontology:write_draft": "本体草稿",
  "data:import": "数据导入",
  "actions:execute": "执行动作",
  "audit:read": "读审计",
};

/**
 * Persistent banner for FDE support sessions (PRD §5.14): rendered on every
 * workspace/settings surface when the session identity is ``fde_support``.
 * Shows the grant's scopes and expiry so both the FDE and the customer can
 * always see the restricted access mode. Renders nothing in dev mode and for
 * regular staff sessions.
 */
export async function SupportGrantBanner() {
  const me = await fetchSessionMe();
  if (me === null || me.actorType !== "fde_support") {
    return null;
  }
  const scopes = me.grantScopes.map((scope) => SCOPE_LABELS[scope] ?? scope);
  const expires = me.grantExpiresAt ? new Date(me.grantExpiresAt).toLocaleString() : null;

  return (
    <div className="border-b border-amber-300 bg-amber-100">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-3 gap-y-1 px-6 py-2 text-xs text-amber-900 md:px-8">
        <span className="inline-flex items-center gap-1.5 font-semibold">
          <span className="h-1.5 w-1.5 rounded-full bg-amber-600" />
          支持授权模式
        </span>
        <span>
          您正以外部支持工程师身份（{me.email}）访问本租户，所有操作都会以
          <span className="font-mono"> fde_support </span>
          记入审计{me.grantId ? `（grant ${me.grantId.slice(0, 8)}）` : ""}。
        </span>
        <span className="font-medium">授权范围：{scopes.join(" · ") || "—"}</span>
        {expires ? <span>到期：{expires}</span> : null}
      </div>
    </div>
  );
}
