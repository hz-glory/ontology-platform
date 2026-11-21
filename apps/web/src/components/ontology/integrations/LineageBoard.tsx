"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import { useState } from "react";
import type { ReactNode } from "react";

import { Badge, Panel, StatusBadge } from "@/components/ontology/ui";
import type {
  LineageConnection,
  LineageDataset,
  LineageObjectType,
  LineageResponse,
} from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { formatSchedule } from "@/lib/integrations";

type LineageBoardProps = {
  lineage: LineageResponse;
};

const cardBase =
  "w-full rounded-xl border p-4 text-left transition duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40";

export function LineageBoard({ lineage }: LineageBoardProps) {
  const timezone = useTimezone();
  const [connectionId, setConnectionId] = useState<string | null>(null);
  const [datasetId, setDatasetId] = useState<string | null>(null);
  const [objectTypeName, setObjectTypeName] = useState<string | null>(null);

  const rows = lineage.connections.flatMap((connection) =>
    connection.datasets.map((dataset) => ({ connection, dataset })),
  );
  const visibleRows = connectionId
    ? rows.filter((row) => row.connection.id === connectionId)
    : rows;
  const objectRows = visibleRows.flatMap((row) =>
    row.dataset.objectTypes.map((objectType) => ({
      connection: row.connection,
      dataset: row.dataset,
      objectType,
    })),
  );
  const visibleObjectRows = datasetId
    ? objectRows.filter((row) => row.dataset.id === datasetId)
    : objectRows;
  const hasFocus = connectionId !== null || datasetId !== null || objectTypeName !== null;

  function pickConnection(id: string) {
    setConnectionId((current) => (current === id ? null : id));
    setDatasetId(null);
    setObjectTypeName(null);
  }

  function pickDataset(id: string) {
    setDatasetId((current) => (current === id ? null : id));
    setObjectTypeName(null);
  }

  function reset() {
    setConnectionId(null);
    setDatasetId(null);
    setObjectTypeName(null);
  }

  return (
    <div className="space-y-6">
      <Panel className="!p-0">
        <div className="grid grid-cols-2 divide-ink/5 sm:grid-cols-3 xl:grid-cols-6">
          <Metric label="连接" value={lineage.summary.connections} />
          <Metric label="数据集" value={lineage.summary.datasets} />
          <Metric label="已映射对象" value={lineage.summary.mappedObjectTypes} />
          <Metric label="未映射对象" value={lineage.summary.unmappedObjectTypes} tone="warning" />
          <Metric label="全部对象类型" value={lineage.summary.objectTypes} />
          <Metric label="映射对象动作" value={lineage.summary.actionTypes} />
        </div>
      </Panel>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-ink/50">
          点击卡片可聚焦一条链路；血缘由实时记录生成，不做静态快照。
        </p>
        {hasFocus ? (
          <button
            type="button"
            onClick={reset}
            className="rounded-full border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 transition hover:border-accent/30 hover:text-accent"
          >
            清除聚焦
          </button>
        ) : null}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Column
          title="连接"
          hint="ERP / MES / CRM / HRM"
          count={lineage.connections.length}
        >
          {lineage.connections.length === 0 ? (
            <ColumnEmpty text="还没有连接。先到数据集成页注册业务系统。" />
          ) : (
            lineage.connections.map((connection) => (
              <ConnectionCard
                key={connection.id}
                connection={connection}
                active={connection.id === connectionId}
                dimmed={connectionId !== null && connection.id !== connectionId}
                onClick={() => pickConnection(connection.id)}
              />
            ))
          )}
        </Column>

        <Column title="数据集" hint="表 / 视图 / 文件 / API" count={visibleRows.length}>
          {visibleRows.length === 0 ? (
            <ColumnEmpty text="该连接下还没有数据集。" />
          ) : (
            visibleRows.map(({ connection, dataset }) => (
              <DatasetCard
                key={dataset.id}
                dataset={dataset}
                connectionName={connection.name}
                active={dataset.id === datasetId}
                dimmed={datasetId !== null && dataset.id !== datasetId}
                onClick={() => pickDataset(dataset.id)}
              />
            ))
          )}
        </Column>

        <Column title="对象类型与动作" hint="本体消费端" count={visibleObjectRows.length}>
          {visibleObjectRows.length === 0 ? (
            <ColumnEmpty text="当前范围内没有已映射的对象类型。" />
          ) : (
            visibleObjectRows.map(({ connection, dataset, objectType }) => (
              <ObjectTypeCard
                key={`${dataset.id}:${objectType.apiName}`}
                objectType={objectType}
                datasetName={dataset.name}
                connectionName={connection.name}
                active={objectType.apiName === objectTypeName}
                dimmed={
                  objectTypeName !== null && objectType.apiName !== objectTypeName
                }
                onClick={() =>
                  setObjectTypeName((current) =>
                    current === objectType.apiName ? null : objectType.apiName,
                  )
                }
              />
            ))
          )}
        </Column>
      </div>

      {lineage.unmappedObjectTypes.length > 0 ? (
        <Panel className="border-amber-200 bg-amber-50/60">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="text-sm font-semibold text-amber-900">未绑定数据源的对象类型</p>
              <p className="mt-1 text-xs text-amber-800/80">
                这些对象没有活动映射，演示时只能手工录入或保持为空。
              </p>
            </div>
            <Badge tone="warning">{lineage.unmappedObjectTypes.length} 个</Badge>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {lineage.unmappedObjectTypes.map((objectType) => (
              <span
                key={objectType.apiName}
                className="rounded-lg border border-amber-200 bg-white px-3 py-1.5 text-xs text-amber-900"
                title={`主键 ${objectType.primaryKey || "未声明"}`}
              >
                {objectType.displayName}
                <span className="ml-2 font-mono text-[10px] text-amber-700/70">
                  {objectType.apiName}
                </span>
              </span>
            ))}
          </div>
        </Panel>
      ) : null}

      <Panel className="border-ink/10 bg-white/60">
        <p className="text-xs font-semibold uppercase tracking-[0.18em] text-ink/35">
          血缘覆盖范围
        </p>
        <p className="mt-2 max-w-4xl text-sm leading-6 text-ink/55">
          当前展示 connection → dataset → object type → action。外部写回目标（ERP/MES
          表或 API）将在 D4 写回与 outbox 投递接入后出现在链路末端。
        </p>
      </Panel>
    </div>
  );
}

function Metric({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: number;
  tone?: "neutral" | "warning";
}) {
  return (
    <div className="border-b border-r border-ink/5 px-5 py-4 last:border-r-0">
      <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-ink/35">
        {label}
      </p>
      <p
        className={`mt-1 text-2xl font-semibold tracking-tight ${
          tone === "warning" && value > 0 ? "text-amber-700" : "text-ink"
        }`}
      >
        {value}
      </p>
    </div>
  );
}

function Column({
  title,
  hint,
  count,
  children,
}: {
  title: string;
  hint: string;
  count: number;
  children: ReactNode;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">{title}</h3>
          <p className="text-[11px] text-ink/40">{hint}</p>
        </div>
        <Badge>{count}</Badge>
      </div>
      <div className="space-y-3">{children}</div>
    </section>
  );
}

function ColumnEmpty({ text }: { text: string }) {
  return (
    <div className="rounded-xl border border-dashed border-ink/15 px-4 py-6 text-xs text-ink/40">
      {text}
    </div>
  );
}

function ConnectionCard({
  connection,
  active,
  dimmed,
  onClick,
}: {
  connection: LineageConnection;
  active: boolean;
  dimmed: boolean;
  onClick: () => void;
}) {
  const timezone = useTimezone();
  const mapped = connection.datasets.reduce(
    (total, dataset) => total + dataset.objectTypes.length,
    0,
  );
  return (
    <button
      type="button"
      onClick={onClick}
      className={`${cardBase} ${
        active
          ? "border-accent/50 bg-accent/5 ring-1 ring-accent/20"
          : "border-ink/10 bg-white hover:border-accent/30"
      } ${dimmed ? "opacity-40" : ""}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold">{connection.name}</span>
        <StatusBadge status={connection.status} />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Badge tone="accent">{connection.type}</Badge>
        <Badge>{connection.datasets.length} 数据集</Badge>
        <Badge>{mapped} 对象</Badge>
      </div>
      <p className="mt-3 text-[11px] text-ink/40">
        最近测试 {formatDateTime(connection.lastTestedAt, timezone)}
      </p>
      {connection.lastError ? (
        <p className="mt-1 line-clamp-2 text-[11px] text-rose-600">{connection.lastError}</p>
      ) : null}
    </button>
  );
}

function DatasetCard({
  dataset,
  connectionName,
  active,
  dimmed,
  onClick,
}: {
  dataset: LineageDataset;
  connectionName: string;
  active: boolean;
  dimmed: boolean;
  onClick: () => void;
}) {
  const timezone = useTimezone();
  return (
    <button
      type="button"
      onClick={onClick}
      className={`${cardBase} ${
        active
          ? "border-accent/50 bg-accent/5 ring-1 ring-accent/20"
          : "border-ink/10 bg-white hover:border-accent/30"
      } ${dimmed ? "opacity-40" : ""}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold">{dataset.name}</span>
        <StatusBadge status={dataset.status} />
      </div>
      <p className="mt-1 font-mono text-[11px] text-ink/45">{dataset.physicalRef}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Badge>{dataset.kind}</Badge>
        <Badge>{dataset.rowCount.toLocaleString()} 行</Badge>
        <Badge>{dataset.columnCount} 列</Badge>
        {dataset.objectTypes.length === 0 ? (
          <Badge tone="warning">未映射</Badge>
        ) : (
          <Badge tone="success">{dataset.objectTypes.length} 对象</Badge>
        )}
      </div>
      <p className="mt-3 text-[11px] text-ink/40">
        来源 {connectionName} · 剖析 {formatDateTime(dataset.lastProfiledAt, timezone)}
      </p>
    </button>
  );
}

function ObjectTypeCard({
  objectType,
  datasetName,
  connectionName,
  active,
  dimmed,
  onClick,
}: {
  objectType: LineageObjectType;
  datasetName: string;
  connectionName: string;
  active: boolean;
  dimmed: boolean;
  onClick: () => void;
}) {
  const timezone = useTimezone();
  return (
    <button
      type="button"
      onClick={onClick}
      className={`${cardBase} ${
        active
          ? "border-accent/50 bg-accent/5 ring-1 ring-accent/20"
          : "border-ink/10 bg-white hover:border-accent/30"
      } ${dimmed ? "opacity-40" : ""}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold">{objectType.displayName}</span>
        {objectType.lastRunStatus ? (
          <StatusBadge status={objectType.lastRunStatus} />
        ) : (
          <Badge>未同步</Badge>
        )}
      </div>
      <p className="mt-0.5 font-mono text-[11px] text-ink/40">{objectType.apiName}</p>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        <Badge tone="accent">{objectType.mode}</Badge>
        <Badge
          tone={objectType.scheduleEnabled ? "success" : "neutral"}
        >
          {formatSchedule(objectType.schedule, objectType.scheduleEnabled)}
        </Badge>
        <Badge>{objectType.objectCount.toLocaleString()} 对象</Badge>
        <Badge>
          {objectType.propertyCount} 字段 / {objectType.linkCount} 关系
        </Badge>
      </div>
      <p className="mt-3 text-[11px] text-ink/40">
        来源 {connectionName} · {datasetName} · 同步 {formatDateTime(objectType.lastSyncedAt, timezone)}
      </p>
      <div className="mt-3 border-t border-ink/5 pt-2">
        <p className="text-[10px] font-semibold uppercase tracking-[0.16em] text-ink/35">
          动作
        </p>
        {objectType.actionTypes.length === 0 ? (
          <p className="mt-1 text-[11px] text-ink/35">暂无动作</p>
        ) : (
          <div className="mt-1 flex flex-wrap gap-1.5">
            {objectType.actionTypes.map((action) => (
              <span
                key={action.apiName}
                className="rounded-md border border-accent/15 bg-accent/5 px-2 py-0.5 text-[11px] text-accent"
                title={action.apiName}
              >
                {action.displayName}
              </span>
            ))}
          </div>
        )}
      </div>
    </button>
  );
}