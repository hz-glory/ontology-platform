import { AutomationControls } from "@/components/ontology/automations/AutomationControls";
import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import { fetchAutomationHistory, fetchAutomations } from "@/lib/api";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type AutomationsPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function AutomationsPage({ params }: AutomationsPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const automations = await fetchAutomations(context.project.id).catch(() => []);
  const histories = await Promise.all(
    automations.map((item) =>
      fetchAutomationHistory(context.project.id, item.apiName).catch(() => []),
    ),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · Automation"
        title="自动化交付"
        description="FDE 在已发布本体中声明条件与效果（动作 / 函数 / 通知 / 回退）；客户只使用日常界面。运行时暂停、静默与手动执行都写入审计历史。"
        actions={<Badge tone="accent">{automations.length} 条规则</Badge>}
      />

      {automations.length === 0 ? (
        <EmptyState
          title="当前版本没有自动化"
          description="在本体包的 spec.automations 中声明条件与效果并发布后，这里会列出可执行的规则。"
        />
      ) : (
        <div className="space-y-4">
          {automations.map((automation, index) => {
            const paused = Boolean(automation.runtime?.paused || automation.runtime?.silenced);
            return (
              <Panel key={automation.apiName}>
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold">{automation.displayName}</h3>
                      <Badge tone={automation.enabled === false ? "neutral" : "accent"}>
                        {automation.enabled === false ? "已禁用" : "已启用"}
                      </Badge>
                      {paused ? <Badge tone="warning">已暂停 / 静默</Badge> : null}
                    </div>
                    <p className="mt-1 font-mono text-[10px] text-ink/40">
                      {automation.apiName} · {automation.objectType}
                    </p>
                  </div>
                  <AutomationControls
                    projectId={context.project.id}
                    name={automation.apiName}
                    paused={paused}
                  />
                </div>

                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  <div>
                    <p className="text-xs font-semibold text-ink/60">条件</p>
                    <pre className="mt-1 max-h-64 overflow-auto rounded-lg bg-ink/5 p-3 text-[11px] leading-5">
                      {JSON.stringify(automation.condition, null, 2)}
                    </pre>
                  </div>
                  <div>
                    <p className="text-xs font-semibold text-ink/60">效果 / 回退</p>
                    <ul className="mt-1 space-y-1 text-xs text-ink/70">
                      {(automation.effects ?? []).map((effect, effectIndex) => (
                        <li key={effectIndex}>
                          #{effectIndex + 1} · {effect.type} · {effect.action ?? effect.function ?? effect.title ?? ""}
                        </li>
                      ))}
                      {(automation.fallback ?? []).map((effect, effectIndex) => (
                        <li key={`fallback-${effectIndex}`} className="text-amber-800">
                          回退 · {effect.type} · {effect.title ?? effect.action ?? effect.function ?? ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                </div>

                <details className="mt-3">
                  <summary className="cursor-pointer text-xs text-ink/50">执行历史</summary>
                  <div className="mt-2 space-y-1">
                    {(histories[index] ?? []).length === 0 ? (
                      <p className="text-xs text-ink/40">暂无执行记录</p>
                    ) : (
                      histories[index].map((event, eventIndex) => (
                        <div
                          key={`${event.createdAt}-${eventIndex}`}
                          className="flex flex-wrap gap-2 rounded-lg border border-ink/10 px-3 py-2 text-[11px]"
                        >
                          <span className="font-mono font-semibold">{event.eventType}</span>
                          <span className="text-ink/50">{event.createdAt}</span>
                          {event.triggeredBy ? (
                            <span className="text-ink/50">by {event.triggeredBy}</span>
                          ) : null}
                          {event.reason ? <span className="text-ink/50">{event.reason}</span> : null}
                          {event.error ? <span className="text-red-700">{event.error}</span> : null}
                        </div>
                      ))
                    )}
                  </div>
                </details>
              </Panel>
            );
          })}
        </div>
      )}
    </div>
  );
}
