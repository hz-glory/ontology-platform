import { Badge, EmptyState, PageHeader, Panel } from "@/components/ontology/ui";
import {
  fetchExplorerComparison,
  fetchExplorerPanels,
  fetchExplorerChart,
  fetchExplorerPivot,
} from "@/lib/api";
import { getDevContext } from "@/lib/ontology";

export const dynamic = "force-dynamic";

type ExplorerPageProps = {
  params: Promise<{ tenant: string; project: string }>;
};

export default async function ExplorerPage({ params }: ExplorerPageProps) {
  const { tenant, project } = await params;
  const context = await getDevContext(tenant, project);
  const panels = await fetchExplorerPanels(context.project.id).catch(() => []);
  const rendered = await Promise.all(
    panels.map(async (panel) => {
      try {
        const data =
          panel.panelType === "chart"
            ? await fetchExplorerChart(context.project.id, panel.apiName)
            : panel.panelType === "pivot"
              ? await fetchExplorerPivot(context.project.id, panel.apiName)
              : await fetchExplorerComparison(context.project.id, panel.apiName);
        return { panel, data };
      } catch {
        return { panel, data: null };
      }
    }),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Ontology · Explorer"
        title="对象探索"
        description="FDE 在本体中配置的图表与对象集比较：客户只读使用，口径随本体版本发布，权限与分类标记在查询层统一执行。"
        actions={<Badge tone="accent">{panels.length} 个面板</Badge>}
      />

      {rendered.length === 0 ? (
        <EmptyState
          title="当前版本没有探索面板"
          description="在本体包的 spec.explorerCharts / spec.explorerComparisons 中声明面板并发布后，这里会自动生成图表与比较视图。"
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {rendered.map(({ panel, data }) => (
            <Panel key={panel.apiName}>
              <div className="flex items-center justify-between gap-3">
                <h3 className="text-sm font-semibold">{panel.displayName}</h3>
                <Badge tone="neutral">
                  {panel.panelType === "chart"
                    ? panel.kind ?? "bar"
                    : panel.panelType === "pivot"
                      ? "pivot"
                      : "compare"}
                </Badge>
              </div>
              <p className="mt-1 font-mono text-[10px] text-ink/40">
                {panel.apiName} · {panel.objectType}
              </p>
              {data === null ? (
                <p className="mt-4 text-xs text-ink/50">面板数据暂不可用</p>
              ) : panel.panelType === "chart" && "points" in data ? (
                <div className="mt-4 space-y-2">
                  {data.points.length === 0 ? (
                    <p className="text-xs text-ink/50">没有可展示的数据</p>
                  ) : (
                    data.points.map((point, index) => {
                      const max = Math.max(
                        1,
                        ...data.points.map((item) => Number(item.value) || 0),
                      );
                      const width = Math.max(4, ((Number(point.value) || 0) / max) * 100);
                      return (
                        <div key={index} className="flex items-center gap-3">
                          <span className="w-28 shrink-0 truncate text-xs text-ink/70">
                            {String(point.label ?? "—")}
                          </span>
                          <div className="h-4 flex-1 rounded bg-ink/5">
                            <div className="h-4 rounded bg-accent/70" style={{ width: `${width}%` }} />
                          </div>
                          <span className="w-12 text-right font-mono text-[11px] text-ink/60">
                            {String(point.value ?? "")}
                          </span>
                        </div>
                      );
                    })
                  )}
                </div>
              ) : "rowKeys" in data ? (
                <div className="mt-4 overflow-x-auto">
                  <table className="w-full border-collapse text-[11px]">
                    <thead>
                      <tr>
                        <th className="border border-ink/10 px-2 py-1 text-left">{data.rows}</th>
                        {data.columnKeys.map((key) => (
                          <th key={key} className="border border-ink/10 px-2 py-1 text-right">
                            {key}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.rowKeys.map((row) => (
                        <tr key={row}>
                          <td className="border border-ink/10 px-2 py-1 font-medium">{row}</td>
                          {data.columnKeys.map((column) => (
                            <td key={column} className="border border-ink/10 px-2 py-1 text-right font-mono">
                              {String(data.cells[row]?.[column] ?? "—")}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : "summary" in data ? (
                <div className="mt-4 space-y-2">
                  <div className="flex gap-3 text-[11px] text-ink/60">
                    <span>新增 {data.summary.added}</span>
                    <span>移除 {data.summary.removed}</span>
                    <span>变更 {data.summary.changed}</span>
                  </div>
                  {data.items.slice(0, 12).map((item) => (
                    <div
                      key={item.primaryKey}
                      className="flex flex-wrap gap-2 rounded-lg border border-ink/10 px-3 py-2 text-[11px]"
                    >
                      <span className="font-mono font-semibold">{item.primaryKey}</span>
                      <Badge
                        tone={
                          item.change === "added"
                            ? "success"
                            : item.change === "removed"
                              ? "danger"
                              : "warning"
                        }
                      >
                        {item.change}
                      </Badge>
                      <span className="text-ink/50">
                        {JSON.stringify(item.before ?? {})} → {JSON.stringify(item.after ?? {})}
                      </span>
                    </div>
                  ))}
                </div>
              ) : null}
            </Panel>
          ))}
        </div>
      )}
    </div>
  );
}
