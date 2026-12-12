import { aggregateActionLogs, fetchActionLogs } from "@/lib/api";
import { getDevContext } from "@/lib/ontology";
import { Badge, PageHeader, Panel } from "@/components/ontology/ui";

export const dynamic = "force-dynamic";

type Props = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ActionLogExplorerPage({ params }: Props) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const logs = await fetchActionLogs(context.project.id, 20).catch(() => ({ items: [], total: 0 }));
  const grouped = await aggregateActionLogs(context.project.id, "status").catch(() => ({ rows: [] }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · Action Log"
        title="行动分析"
        description="动作执行历史作为只读本体对象：可按类型/状态/操作者/目标对象查询与聚合，并一跳到目标对象；敏感字段按分类标记脱敏。"
        actions={<Badge tone="accent">{logs.total} 条执行</Badge>}
      />
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel>
          <h3 className="text-sm font-semibold">状态分布</h3>
          <div className="mt-3 space-y-2">
            {grouped.rows.map((row, index) => (
              <div key={index} className="flex items-center justify-between rounded border border-ink/10 px-3 py-2 text-xs">
                <span>{String(row.group.status ?? "—")}</span>
                <span className="font-mono">{String(row.metrics.value ?? "")}</span>
              </div>
            ))}
            {grouped.rows.length === 0 ? <p className="text-xs text-ink/50">暂无数据</p> : null}
          </div>
        </Panel>
        <Panel>
          <h3 className="text-sm font-semibold">最近执行</h3>
          <div className="mt-3 space-y-2">
            {logs.items.map((item) => (
              <div key={item.primaryKey} className="rounded border border-ink/10 px-3 py-2 text-[11px]">
                <div className="flex flex-wrap gap-2">
                  <span className="font-mono">{item.primaryKey.slice(0, 8)}</span>
                  <Badge tone="neutral">{String(item.data.status ?? "")}</Badge>
                  <span>{String(item.data.actionType ?? "")}</span>
                </div>
                {item.links[0] ? (
                  <p className="mt-1 text-ink/50">
                    目标：{String(item.links[0].objectType)} / {String(item.links[0].primaryKey)}
                  </p>
                ) : null}
              </div>
            ))}
            {logs.items.length === 0 ? <p className="text-xs text-ink/50">暂无数据</p> : null}
          </div>
        </Panel>
      </div>
    </div>
  );
}
