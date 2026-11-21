"use client";

import { useTimezone } from "@/components/workspace/TimezoneProvider";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState, useTransition } from "react";
import type { ReactNode } from "react";

import { Badge, EmptyState, Panel, StatusBadge } from "@/components/ontology/ui";
import type {
  Connection,
  Dataset,
  LinkTypeIndex,
  MappingIssue,
  MappingPreview,
  MappingValidation,
  ObjectMapping,
  ObjectTypeIndex,
  SyncRun,
} from "@/lib/api";
import {
  createConnectionAction,
  createDatasetAction,
  previewMappingAction,
  profileDatasetAction,
  saveMappingAction,
  syncMappingAction,
  testConnectionAction,
  validateMappingAction,
} from "@/app/w/[tenant]/p/[project]/ontology/integrations/actions";
import type { ActionFailure } from "@/lib/integrations";
import {
  TRANSFORM_KINDS,
  buildMappingInput,
  formatSchedule,
  formatStats,
  linkRowsFor,
  propertyRowsFor,
} from "@/lib/integrations";
import type { LinkRow, PropertyRow } from "@/lib/integrations";
import { formatDataType, formatDateTime } from "@/lib/format";

type IntegrationWorkbenchProps = {
  tenant: string;
  project: string;
  basePath: string;
  connections: Connection[];
  datasets: Dataset[];
  mappings: ObjectMapping[];
  objectTypes: ObjectTypeIndex[];
  linkTypes: LinkTypeIndex[];
  runsByMapping: Record<string, SyncRun[]>;
};

type MappingForm = {
  mappingId: string | null;
  objectType: string;
  datasetId: string;
  mode: "full" | "incremental";
  keyColumn: string;
  watermarkColumn: string;
  tombstoneColumn: string;
  batchSize: number;
  conflictPolicy: string;
  schedule: "manual" | "hourly" | "daily";
  scheduleEnabled: boolean;
  propertyRows: PropertyRow[];
  linkRows: LinkRow[];
};

const inputClass =
  "w-full rounded-lg border border-ink/15 bg-white px-3 py-2 text-sm text-ink outline-none transition focus:border-accent disabled:bg-ink/5 disabled:text-ink/40";
const labelClass = "text-xs font-semibold text-ink/50";

export function IntegrationWorkbench(props: IntegrationWorkbenchProps) {
  const timezone = useTimezone();
  return (
    <div className="space-y-8">
      <SectionNav />
      <ConnectionSection {...props} />
      <DatasetSection {...props} />
      <MappingSection {...props} />
    </div>
  );
}

function SectionNav() {
  return (
    <nav className="flex flex-wrap gap-2 text-xs font-semibold">
      {[
        ["#connections", "连接"],
        ["#datasets", "数据集"],
        ["#mappings", "对象映射"],
      ].map(([href, label]) => (
        <a
          key={href}
          href={href}
          className="rounded-full border border-ink/10 bg-white px-3 py-1.5 text-ink/60 transition hover:border-accent/30 hover:text-accent"
        >
          {label}
        </a>
      ))}
    </nav>
  );
}

// ---------------------------------------------------------------------------
// Connections
// ---------------------------------------------------------------------------

function ConnectionSection({
  tenant,
  project,
  connections,
}: IntegrationWorkbenchProps) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [showForm, setShowForm] = useState(connections.length === 0);
  const [name, setName] = useState("MES");
  const [connectionType, setConnectionType] = useState<
    "postgresql" | "rest" | "csv"
  >("postgresql");
  const [mode, setMode] = useState<"dsn" | "fields">("dsn");
  const [dsn, setDsn] = useState("");
  const [host, setHost] = useState("127.0.0.1");
  const [port, setPort] = useState("5432");
  const [database, setDatabase] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:9000");
  const [testPath, setTestPath] = useState("/health");
  const [timeoutSeconds, setTimeoutSeconds] = useState("10");
  const [headersJson, setHeadersJson] = useState("");
  const [csvBasePath, setCsvBasePath] = useState("");
  const [csvTestPath, setCsvTestPath] = useState("");
  const [csvDelimiter, setCsvDelimiter] = useState(",");
  const [csvEncoding, setCsvEncoding] = useState("utf-8-sig");
  const [failure, setFailure] = useState<ActionFailure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  function submit() {
    setFailure(null);
    setNotice(null);
    let config: Record<string, unknown>;
    if (connectionType === "rest") {
      if (!baseUrl.trim()) {
        setFailure({
          ok: false,
          code: "BASE_URL_REQUIRED",
          message: "请填写 REST Base URL",
          details: [],
        });
        return;
      }
      let headers: Record<string, string> = {};
      if (headersJson.trim()) {
        try {
          const parsed: unknown = JSON.parse(headersJson);
          if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
            throw new Error("headers must be an object");
          }
          headers = Object.fromEntries(
            Object.entries(parsed as Record<string, unknown>).map(([key, value]) => [
              key,
              String(value),
            ]),
          );
        } catch {
          setFailure({
            ok: false,
            code: "INVALID_HEADERS",
            message: "Headers 必须是 JSON 对象，例如 {\"Authorization\":\"Bearer …\"}",
            details: [],
          });
          return;
        }
      }
      config = {
        baseUrl: baseUrl.trim(),
        testPath: testPath.trim() || undefined,
        timeoutSeconds: Number(timeoutSeconds) || 10,
        ...(Object.keys(headers).length > 0 ? { headers } : {}),
      };
    } else if (connectionType === "csv") {
      if (!csvBasePath.trim()) {
        setFailure({
          ok: false,
          code: "BASE_PATH_REQUIRED",
          message: "请填写 CSV 文件目录 basePath",
          details: [],
        });
        return;
      }
      config = {
        basePath: csvBasePath.trim(),
        testPath: csvTestPath.trim() || undefined,
        delimiter: csvDelimiter || ",",
        encoding: csvEncoding.trim() || "utf-8-sig",
      };
    } else {
      config =
        mode === "dsn"
          ? { dsn: dsn.trim() }
          : {
              host: host.trim(),
              port: port.trim(),
              database: database.trim(),
              username: username.trim(),
              password,
            };
      if (mode === "dsn" && !dsn.trim()) {
        setFailure({
          ok: false,
          code: "DSN_REQUIRED",
          message: "请填写 PostgreSQL DSN",
          details: [],
        });
        return;
      }
    }
    startTransition(async () => {
      const result = await createConnectionAction({
        tenant,
        project,
        name: name.trim(),
        type: connectionType,
        config,
      });
      if (result.ok) {
        setNotice(`连接 ${result.data.name} 已创建，请测试连通性。`);
        setDsn("");
        setPassword("");
        setHeadersJson("");
        setShowForm(false);
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  return (
    <section id="connections" className="scroll-mt-24 space-y-4">
      <SectionHeader
        eyebrow="Step 1 · Source"
        title="连接"
        description="登记 ERP/MES/CRM/HRM 源库、API 或文件。PostgreSQL 源读取表/视图；REST/JSON 源读取 GET 接口并支持 recordsPath、请求参数与 watermark 增量；CSV 源读取 basePath 下的相对路径文件。读取接口会脱敏 DSN、密码与 Authorization。"
        count={`${connections.length} 个连接`}
        action={
          <button
            type="button"
            onClick={() => setShowForm((value) => !value)}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white"
          >
            {showForm ? "收起表单" : "新增连接"}
          </button>
        }
      />

      <Feedback failure={failure} notice={notice} />

      {showForm ? (
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold">
              新增{" "}
              {connectionType === "rest"
                ? "REST/JSON"
                : connectionType === "csv"
                  ? "CSV 文件"
                  : "PostgreSQL"}{" "}
              连接
            </h3>
            <Badge tone="accent">{connectionType}</Badge>
          </div>
          <div className="mt-4 grid gap-4 md:grid-cols-3">
            <label className="space-y-1">
              <span className={labelClass}>名称</span>
              <input
                className={inputClass}
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="MES"
              />
            </label>
            <label className="space-y-1">
              <span className={labelClass}>类型</span>
              <select
                className={inputClass}
                value={connectionType}
                onChange={(event) => {
                  const next = event.target.value;
                  setConnectionType(
                    next === "rest" ? "rest" : next === "csv" ? "csv" : "postgresql",
                  );
                }}
              >
                <option value="postgresql">PostgreSQL</option>
                <option value="rest">REST / JSON</option>
                <option value="csv">CSV 文件</option>
              </select>
            </label>
            {connectionType === "postgresql" ? (
              <label className="space-y-1">
                <span className={labelClass}>填写方式</span>
                <select
                  className={inputClass}
                  value={mode}
                  onChange={(event) =>
                    setMode(event.target.value === "fields" ? "fields" : "dsn")
                  }
                >
                  <option value="dsn">DSN</option>
                  <option value="fields">主机 / 数据库 / 用户</option>
                </select>
              </label>
            ) : connectionType === "rest" ? (
              <label className="space-y-1">
                <span className={labelClass}>超时（秒）</span>
                <input
                  className={inputClass}
                  value={timeoutSeconds}
                  onChange={(event) => setTimeoutSeconds(event.target.value)}
                  inputMode="decimal"
                />
              </label>
            ) : (
              <label className="space-y-1">
                <span className={labelClass}>分隔符</span>
                <input
                  className={inputClass}
                  value={csvDelimiter}
                  onChange={(event) => setCsvDelimiter(event.target.value)}
                  maxLength={1}
                />
              </label>
            )}
          </div>

          {connectionType === "postgresql" ? (
            mode === "dsn" ? (
              <label className="mt-4 block space-y-1">
                <span className={labelClass}>DSN</span>
                <textarea
                  className={`${inputClass} min-h-20 font-mono text-xs`}
                  value={dsn}
                  onChange={(event) => setDsn(event.target.value)}
                  placeholder="postgresql+psycopg://user:password@host:5432/database"
                />
                <span className="block text-xs text-ink/40">
                  本地演示可直接使用测试库 DSN；提交后 API 只回显 {"***"}。
                </span>
              </label>
            ) : (
              <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
                <Field label="Host" value={host} onChange={setHost} />
                <Field label="Port" value={port} onChange={setPort} />
                <Field label="Database" value={database} onChange={setDatabase} />
                <Field label="Username" value={username} onChange={setUsername} />
                <Field
                  label="Password"
                  value={password}
                  onChange={setPassword}
                  type="password"
                />
              </div>
            )
          ) : connectionType === "rest" ? (
            <div className="mt-4 space-y-4">
              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-1">
                  <span className={labelClass}>Base URL</span>
                  <input
                    className={inputClass}
                    value={baseUrl}
                    onChange={(event) => setBaseUrl(event.target.value)}
                    placeholder="https://mes.example.com/api"
                  />
                </label>
                <label className="space-y-1">
                  <span className={labelClass}>测试路径</span>
                  <input
                    className={inputClass}
                    value={testPath}
                    onChange={(event) => setTestPath(event.target.value)}
                    placeholder="/health"
                  />
                </label>
              </div>
              <label className="block space-y-1">
                <span className={labelClass}>Headers（JSON，可选）</span>
                <textarea
                  className={`${inputClass} min-h-20 font-mono text-xs`}
                  value={headersJson}
                  onChange={(event) => setHeadersJson(event.target.value)}
                  placeholder={'{"Authorization": "Bearer demo-token"}'}
                />
                <span className="block text-xs text-ink/40">
                  请求测试与读取数据集时统一附加；Authorization、token 等字段读取时脱敏。
                </span>
              </label>
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              <div className="grid gap-4 md:grid-cols-2">
                <label className="space-y-1">
                  <span className={labelClass}>文件目录 basePath</span>
                  <input
                    className={inputClass}
                    value={csvBasePath}
                    onChange={(event) => setCsvBasePath(event.target.value)}
                    placeholder="/data/exports"
                  />
                  <span className="block text-[11px] text-ink/40">
                    数据集只能读取该目录内的相对路径，禁止 {".."} 越界。
                  </span>
                </label>
                <label className="space-y-1">
                  <span className={labelClass}>测试文件（可选）</span>
                  <input
                    className={inputClass}
                    value={csvTestPath}
                    onChange={(event) => setCsvTestPath(event.target.value)}
                    placeholder="suppliers.csv"
                  />
                </label>
              </div>
              <label className="block space-y-1 md:w-1/2">
                <span className={labelClass}>编码</span>
                <input
                  className={inputClass}
                  value={csvEncoding}
                  onChange={(event) => setCsvEncoding(event.target.value)}
                  placeholder="utf-8-sig"
                />
              </label>
            </div>
          )}

          <div className="mt-5 flex justify-end">
            <button
              type="button"
              disabled={
                pending ||
                !name.trim() ||
                (connectionType === "rest" && !baseUrl.trim()) ||
                (connectionType === "csv" && !csvBasePath.trim())
              }
              onClick={submit}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {pending ? "创建中…" : "创建连接"}
            </button>
          </div>
        </Panel>
      ) : null}

      {connections.length === 0 ? (
        <EmptyState
          title="还没有数据源连接"
          description="先创建一个 PostgreSQL、REST/JSON 或 CSV 连接，再登记数据集并剖析字段。"
        />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {connections.map((connection) => (
            <ConnectionCard
              key={connection.id}
              tenant={tenant}
              project={project}
              connection={connection}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function ConnectionCard({
  tenant,
  project,
  connection,
}: {
  tenant: string;
  project: string;
  connection: Connection;
}) {
  const timezone = useTimezone();
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [failure, setFailure] = useState<ActionFailure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  function test() {
    setFailure(null);
    setNotice(null);
    startTransition(async () => {
      const result = await testConnectionAction({
        tenant,
        project,
        connectionId: connection.id,
      });
      if (result.ok) {
        setNotice("连接测试成功");
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-base font-semibold">{connection.name}</p>
          <p className="mt-0.5 font-mono text-xs text-ink/40">
            {connection.type}
          </p>
        </div>
        <StatusBadge status={connection.status} />
      </div>
      <dl className="mt-4 space-y-1.5 text-xs text-ink/55">
        <div className="flex gap-2">
          <dt className="w-16 shrink-0 text-ink/40">配置</dt>
          <dd className="break-all font-mono text-[11px]">
            {describeConfig(connection.config)}
          </dd>
        </div>
        <div className="flex gap-2">
          <dt className="w-16 shrink-0 text-ink/40">最近测试</dt>
          <dd>{formatDateTime(connection.lastTestedAt, timezone)}</dd>
        </div>
        {connection.lastError ? (
          <div className="flex gap-2 text-rose-700">
            <dt className="w-16 shrink-0">错误</dt>
            <dd className="break-all">{connection.lastError}</dd>
          </div>
        ) : null}
      </dl>
      <div className="mt-4 flex items-center justify-between gap-3">
        <button
          type="button"
          onClick={test}
          disabled={pending}
          className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5 disabled:opacity-50"
        >
          {pending ? "测试中…" : "测试连接"}
        </button>
        <span className="text-[11px] text-ink/40">
          {notice ?? "secret 不会回显"}
        </span>
      </div>
      {failure ? (
        <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {failure.code} · {failure.message}
        </p>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Datasets
// ---------------------------------------------------------------------------

function DatasetSection({
  tenant,
  project,
  connections,
  datasets,
}: IntegrationWorkbenchProps) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [showForm, setShowForm] = useState(datasets.length === 0);
  const [connectionId, setConnectionId] = useState(connections[0]?.id ?? "");
  const [name, setName] = useState("MES work orders");
  const [physicalRef, setPhysicalRef] = useState("mes.work_order");
  const [kind, setKind] = useState("table");
  const [recordsPath, setRecordsPath] = useState("data.items");
  const [primaryKey, setPrimaryKey] = useState("");
  const [watermarkParam, setWatermarkParam] = useState("since");
  const [paramsJson, setParamsJson] = useState("");
  const [failure, setFailure] = useState<ActionFailure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // The connection list can arrive after this section first rendered (a new
  // connection is created above and the server props are refreshed), so keep a
  // derived value instead of only trusting the initial state snapshot.
  const selectedConnectionId =
    connections.some((connection) => connection.id === connectionId)
      ? connectionId
      : (connections[0]?.id ?? "");
  const selectedConnection = connections.find(
    (connection) => connection.id === selectedConnectionId,
  );
  const isRest = selectedConnection?.type === "rest";
  const isCsv = selectedConnection?.type === "csv";

  function submit() {
    setFailure(null);
    setNotice(null);
    if (!selectedConnectionId) {
      setFailure({
        ok: false,
        code: "CONNECTION_REQUIRED",
        message: "请先创建并选择一个连接",
        details: [],
      });
      return;
    }
    let config: Record<string, unknown> | undefined;
    if (isRest) {
      let params: Record<string, unknown> = {};
      if (paramsJson.trim()) {
        try {
          const parsed: unknown = JSON.parse(paramsJson);
          if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
            throw new Error("params must be an object");
          }
          params = parsed as Record<string, unknown>;
        } catch {
          setFailure({
            ok: false,
            code: "INVALID_PARAMS",
            message: "请求参数必须是 JSON 对象，例如 {\"region\":\"APAC\"}",
            details: [],
          });
          return;
        }
      }
      config = {
        ...(recordsPath.trim() ? { recordsPath: recordsPath.trim() } : {}),
        ...(primaryKey.trim() ? { primaryKey: primaryKey.trim() } : {}),
        ...(watermarkParam.trim()
          ? { watermarkParam: watermarkParam.trim() }
          : {}),
        ...(Object.keys(params).length > 0 ? { params } : {}),
      };
    } else if (isCsv) {
      config = primaryKey.trim() ? { primaryKey: primaryKey.trim() } : undefined;
    }
    startTransition(async () => {
      const result = await createDatasetAction({
        tenant,
        project,
        connectionId: selectedConnectionId,
        name: name.trim(),
        kind: isRest ? "api" : isCsv ? "file" : kind,
        physicalRef: physicalRef.trim(),
        config,
      });
      if (result.ok) {
        setNotice(`数据集 ${result.data.name} 已创建，请剖析字段。`);
        setShowForm(false);
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  return (
    <section id="datasets" className="scroll-mt-24 space-y-4">
      <SectionHeader
        eyebrow="Step 2 · Dataset"
        title="数据集"
        description="数据集指向 PostgreSQL 表/视图、REST/JSON 接口或 CSV 文件。剖析会读取列、类型、主键、空值率、基数、样例与行数；REST 数据集可配置 recordsPath、请求参数与 watermark 查询参数。未剖析的数据集不能创建有效映射。"
        count={`${datasets.length} 个数据集`}
        action={
          <button
            type="button"
            onClick={() => setShowForm((value) => !value)}
            disabled={connections.length === 0}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:opacity-40"
          >
            {showForm ? "收起表单" : "新增数据集"}
          </button>
        }
      />

      <Feedback failure={failure} notice={notice} />

      {showForm ? (
        <Panel>
          <h3 className="text-base font-semibold">登记数据集</h3>
          <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <label className="space-y-1">
              <span className={labelClass}>连接</span>
              <select
                className={inputClass}
                value={selectedConnectionId}
                onChange={(event) => {
                  const nextId = event.target.value;
                  const next = connections.find(
                    (connection) => connection.id === nextId,
                  );
                  setConnectionId(nextId);
                  if (next?.type === "rest") {
                    setName("CRM suppliers");
                    setPhysicalRef("/api/suppliers");
                  } else if (next?.type === "csv") {
                    setName("CSV suppliers");
                    setPhysicalRef("suppliers.csv");
                  } else {
                    setName("MES work orders");
                    setPhysicalRef("mes.work_order");
                  }
                }}
              >
                {connections.map((connection) => (
                  <option key={connection.id} value={connection.id}>
                    {connection.name} · {connection.type}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>名称</span>
              <input
                className={inputClass}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </label>
            <label className="space-y-1">
              <span className={labelClass}>
                {isRest ? "接口路径" : isCsv ? "文件相对路径" : "物理引用"}
              </span>
              <input
                className={inputClass}
                value={physicalRef}
                onChange={(event) => setPhysicalRef(event.target.value)}
                placeholder={
                  isRest
                    ? "/api/suppliers"
                    : isCsv
                      ? "exports/suppliers.csv"
                      : "schema.table"
                }
              />
            </label>
            <label className="space-y-1">
              <span className={labelClass}>类型</span>
              {isRest || isCsv ? (
                <input
                  className={inputClass}
                  value={isRest ? "api" : "file"}
                  readOnly
                />
              ) : (
                <select
                  className={inputClass}
                  value={kind}
                  onChange={(event) => setKind(event.target.value)}
                >
                  <option value="table">table</option>
                  <option value="view">view</option>
                </select>
              )}
            </label>
          </div>
          {isRest ? (
            <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              <label className="space-y-1">
                <span className={labelClass}>recordsPath</span>
                <input
                  className={inputClass}
                  value={recordsPath}
                  onChange={(event) => setRecordsPath(event.target.value)}
                  placeholder="data.items"
                />
                <span className="block text-[11px] text-ink/40">
                  留空时自动查找 items/records/results/rows/data。
                </span>
              </label>
              <label className="space-y-1">
                <span className={labelClass}>主键列</span>
                <input
                  className={inputClass}
                  value={primaryKey}
                  onChange={(event) => setPrimaryKey(event.target.value)}
                  placeholder="supplier_id"
                />
                <span className="block text-[11px] text-ink/40">
                  留空时按 id / *Id / *_id 推断。
                </span>
              </label>
              <label className="space-y-1">
                <span className={labelClass}>watermark 参数</span>
                <input
                  className={inputClass}
                  value={watermarkParam}
                  onChange={(event) => setWatermarkParam(event.target.value)}
                  placeholder="since"
                />
                <span className="block text-[11px] text-ink/40">
                  增量同步时把上次 watermark 作为该查询参数发送。
                </span>
              </label>
              <label className="space-y-1">
                <span className={labelClass}>请求参数（JSON）</span>
                <textarea
                  className={`${inputClass} min-h-[4.5rem] font-mono text-xs`}
                  value={paramsJson}
                  onChange={(event) => setParamsJson(event.target.value)}
                  placeholder={'{"region":"APAC"}'}
                />
              </label>
            </div>
          ) : isCsv ? (
            <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              <label className="space-y-1">
                <span className={labelClass}>主键列（可选）</span>
                <input
                  className={inputClass}
                  value={primaryKey}
                  onChange={(event) => setPrimaryKey(event.target.value)}
                  placeholder="supplier_id"
                />
                <span className="block text-[11px] text-ink/40">
                  留空时按唯一非空的 id / *Id / *_id 推断。
                </span>
              </label>
            </div>
          ) : null}
          <div className="mt-5 flex justify-end">
            <button
              type="button"
              disabled={pending || !name.trim() || !physicalRef.trim()}
              onClick={submit}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {pending ? "创建中…" : "创建数据集"}
            </button>
          </div>
        </Panel>
      ) : null}

      {datasets.length === 0 ? (
        <EmptyState
          title="还没有数据集"
          description="登记源表、视图、API 或 CSV 文件后执行剖析，平台会记录列信息、空值率与基数供字段映射使用。"
        />
      ) : (
        <div className="space-y-3">
          {datasets.map((dataset) => (
            <DatasetCard
              key={dataset.id}
              tenant={tenant}
              project={project}
              dataset={dataset}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function DatasetCard({
  tenant,
  project,
  dataset,
}: {
  tenant: string;
  project: string;
  dataset: Dataset;
}) {
  const timezone = useTimezone();
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [failure, setFailure] = useState<ActionFailure | null>(null);

  function profile() {
    setFailure(null);
    startTransition(async () => {
      const result = await profileDatasetAction({
        tenant,
        project,
        datasetId: dataset.id,
      });
      if (result.ok) {
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  return (
    <div className="rounded-2xl border border-ink/10 bg-white p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-base font-semibold">{dataset.name}</p>
            <StatusBadge status={dataset.status} />
            <Badge>{dataset.kind}</Badge>
          </div>
          <p className="mt-1 font-mono text-xs text-ink/45">{dataset.physicalRef}</p>
          {dataset.kind === "api" ? (
            <p className="mt-1 text-[11px] text-ink/40">
              {describeRestDataset(dataset.config)}
            </p>
          ) : dataset.kind === "file" ? (
            <p className="mt-1 text-[11px] text-ink/40">
              {describeFileDataset(dataset.config)}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink/50">
          <span>{dataset.rowCount} 行</span>
          <span>{dataset.columns.length} 列</span>
          <span>剖析 {formatDateTime(dataset.lastProfiledAt, timezone)}</span>
          <button
            type="button"
            onClick={profile}
            disabled={pending}
            className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink hover:bg-ink/5 disabled:opacity-50"
          >
            {pending ? "剖析中…" : "剖析字段"}
          </button>
        </div>
      </div>

      {dataset.lastError ? (
        <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {dataset.lastError}
        </p>
      ) : null}
      {failure ? (
        <p className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
          {failure.code} · {failure.message}
        </p>
      ) : null}

      {dataset.columns.length === 0 ? (
        <p className="mt-3 text-xs text-ink/45">
          尚未剖析。剖析后显示列名、类型、主键与可空性。
        </p>
      ) : (
        <details className="mt-3">
          <summary className="cursor-pointer text-xs font-semibold text-accent">
            查看 {dataset.columns.length} 个字段
          </summary>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full min-w-[36rem] text-left text-xs">
              <thead className="text-ink/40">
                <tr>
                  <th className="py-1 pr-3 font-medium">列</th>
                  <th className="py-1 pr-3 font-medium">类型</th>
                  <th className="py-1 pr-3 font-medium">主键</th>
                  <th className="py-1 pr-3 font-medium">可空</th>
                  <th className="py-1 pr-3 font-medium">空值率</th>
                  <th className="py-1 pr-3 font-medium">基数</th>
                </tr>
              </thead>
              <tbody className="text-ink/65">
                {dataset.columns.map((column) => (
                  <tr key={column.id} className="border-t border-ink/5">
                    <td className="py-1 pr-3 font-mono">{column.name}</td>
                    <td className="py-1 pr-3">{column.dataType}</td>
                    <td className="py-1 pr-3">{column.isPrimaryKey ? "是" : "—"}</td>
                    <td className="py-1 pr-3">{column.nullable ? "是" : "否"}</td>
                    <td className="py-1 pr-3">
                      {dataset.rowCount > 0
                        ? `${((column.nullCount / dataset.rowCount) * 100).toFixed(1)}%`
                        : "—"}
                    </td>
                    <td className="py-1 pr-3">{column.distinctCount}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Mappings
// ---------------------------------------------------------------------------

function MappingSection({
  tenant,
  project,
  basePath,
  datasets,
  mappings,
  objectTypes,
  linkTypes,
  runsByMapping,
}: IntegrationWorkbenchProps) {
  const router = useRouter();
  const [form, setForm] = useState<MappingForm | null>(null);
  const [failure, setFailure] = useState<ActionFailure | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [validation, setValidation] = useState<MappingValidation | null>(null);
  const [preview, setPreview] = useState<MappingPreview | null>(null);
  const [syncRun, setSyncRun] = useState<SyncRun | null>(null);
  const [pending, startTransition] = useTransition();
  const [pendingAction, setPendingAction] = useState<string | null>(null);

  const mappingById = useMemo(
    () => new Map(mappings.map((mapping) => [mapping.id, mapping])),
    [mappings],
  );

  function resetResults() {
    setValidation(null);
    setPreview(null);
    setSyncRun(null);
    setFailure(null);
    setNotice(null);
  }

  function openNew() {
    resetResults();
    const mapped = new Set(mappings.map((mapping) => mapping.objectType));
    const objectType =
      objectTypes.find((item) => !mapped.has(item.apiName)) ?? objectTypes[0];
    const dataset =
      datasets.find((item) => item.columns.length > 0) ?? datasets[0];
    if (!objectType || !dataset) {
      setFailure({
        ok: false,
        code: "PREREQUISITE_MISSING",
        message: "需要至少一个已剖析数据集和一个已发布对象类型",
        details: [],
      });
      return;
    }
    setForm(newForm(objectType, dataset, null, linkTypes, objectTypes));
  }

  function openEdit(mapping: ObjectMapping) {
    resetResults();
    const objectType = objectTypes.find((item) => item.apiName === mapping.objectType);
    const dataset = datasets.find((item) => item.id === mapping.datasetId);
    if (!objectType || !dataset) {
      setFailure({
        ok: false,
        code: "PREREQUISITE_MISSING",
        message: "映射引用的对象类型或数据集已不存在",
        details: [],
      });
      return;
    }
    setForm(newForm(objectType, dataset, mapping, linkTypes, objectTypes));
  }

  function changeObjectType(objectTypeName: string) {
    setForm((current) => {
      if (!current) {
        return current;
      }
      const objectType = objectTypes.find((item) => item.apiName === objectTypeName);
      const dataset = datasets.find((item) => item.id === current.datasetId);
      if (!objectType || !dataset) {
        return current;
      }
      return newForm(objectType, dataset, null, linkTypes, objectTypes, current.mappingId);
    });
    resetResults();
  }

  function changeDataset(datasetId: string) {
    setForm((current) => {
      if (!current) {
        return current;
      }
      const objectType = objectTypes.find((item) => item.apiName === current.objectType);
      const dataset = datasets.find((item) => item.id === datasetId);
      if (!objectType || !dataset) {
        return current;
      }
      const existing = current.mappingId
        ? (mappings.find((item) => item.id === current.mappingId) ?? null)
        : null;
      const next = newForm(
        objectType,
        dataset,
        existing,
        linkTypes,
        objectTypes,
        current.mappingId,
      );
      return {
        ...next,
        mode: current.mode,
        batchSize: current.batchSize,
        conflictPolicy: current.conflictPolicy,
        schedule: current.schedule,
        scheduleEnabled: current.scheduleEnabled,
      };
    });
    resetResults();
  }

  function updateRow(index: number, patch: Partial<PropertyRow>) {
    setForm((current) => {
      if (!current) {
        return current;
      }
      const objectType = objectTypes.find((item) => item.apiName === current.objectType);
      const primaryKey = objectType?.primaryKey;
      const propertyRows = current.propertyRows.map((row, rowIndex) =>
        rowIndex === index ? { ...row, ...patch } : row,
      );
      const keyRow = propertyRows.find((row) => row.propertyName === primaryKey);
      return {
        ...current,
        propertyRows,
        keyColumn:
          patch.columnName !== undefined && keyRow
            ? keyRow.columnName
            : current.keyColumn,
      };
    });
  }

  function updateLink(index: number, patch: Partial<LinkRow>) {
    setForm((current) =>
      current
        ? {
            ...current,
            linkRows: current.linkRows.map((row, rowIndex) =>
              rowIndex === index ? { ...row, ...patch } : row,
            ),
          }
        : current,
    );
  }

  function save() {
    if (!form) {
      return;
    }
    const objectType = objectTypes.find((item) => item.apiName === form.objectType);
    const dataset = datasets.find((item) => item.id === form.datasetId);
    if (!objectType || !dataset) {
      return;
    }
    const built = buildMappingInput({
      objectType,
      dataset,
      existing: form.mappingId ? mappingById.get(form.mappingId) : undefined,
      mode: form.mode,
      keyColumn: form.keyColumn,
      watermarkColumn: form.watermarkColumn,
      tombstoneColumn: form.tombstoneColumn,
      batchSize: form.batchSize,
      conflictPolicy: form.conflictPolicy,
      schedule: form.schedule,
      scheduleEnabled: form.scheduleEnabled,
      propertyRows: form.propertyRows,
      linkRows: form.linkRows,
    });
    if (!built.ok) {
      setFailure({
        ok: false,
        code: "INVALID_MAPPING",
        message: built.message,
        details: [],
      });
      return;
    }
    resetResults();
    setPendingAction("save");
    startTransition(async () => {
      const result = await saveMappingAction({
        tenant,
        project,
        mappingId: form.mappingId ?? undefined,
        mapping: built.value,
      });
      setPendingAction(null);
      if (result.ok) {
        setForm((current) =>
          current ? { ...current, mappingId: result.data.id } : current,
        );
        setNotice(`映射已保存 · ${result.data.objectType} → ${dataset.name}`);
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  function runAction(kind: "validate" | "preview" | "full" | "incremental") {
    const mappingId = form?.mappingId;
    if (!mappingId) {
      setFailure({
        ok: false,
        code: "MAPPING_NOT_SAVED",
        message: "请先保存映射，再执行校验、预览或同步",
        details: [],
      });
      return;
    }
    setFailure(null);
    setNotice(null);
    setPendingAction(kind);
    startTransition(async () => {
      if (kind === "validate") {
        const result = await validateMappingAction({ tenant, project, mappingId });
        setPendingAction(null);
        if (result.ok) {
          setValidation(result.data);
        } else {
          setFailure(result);
        }
        return;
      }
      if (kind === "preview") {
        const result = await previewMappingAction({
          tenant,
          project,
          mappingId,
          limit: 5,
        });
        setPendingAction(null);
        if (result.ok) {
          setPreview(result.data);
        } else {
          setFailure(result);
        }
        return;
      }
      const result = await syncMappingAction({
        tenant,
        project,
        mappingId,
        mode: kind,
      });
      setPendingAction(null);
      if (result.ok) {
        setSyncRun(result.data);
        setNotice(
          `同步完成 · ${result.data.status} · ${formatStats(result.data.stats)}`,
        );
        router.refresh();
      } else {
        setFailure(result);
      }
    });
  }

  const objectType = form
    ? objectTypes.find((item) => item.apiName === form.objectType)
    : undefined;
  const dataset = form
    ? datasets.find((item) => item.id === form.datasetId)
    : undefined;
  const columns = dataset?.columns ?? [];
  const mappedTypes = new Set(mappings.map((mapping) => mapping.objectType));
  const canCreate =
    objectTypes.length > 0 &&
    datasets.some((item) => item.columns.length > 0);

  return (
    <section id="mappings" className="scroll-mt-24 space-y-4">
      <SectionHeader
        eyebrow="Step 3 · Mapping"
        title="对象映射与同步"
        description="把已发布对象类型绑定到数据集。映射主键列、属性列、可选转换与出向外键，然后校验、预览并执行全量或增量同步。"
        count={`${mappings.length} 个映射`}
        action={
          <button
            type="button"
            onClick={openNew}
            disabled={!canCreate}
            className="rounded-lg bg-ink px-3 py-2 text-xs font-semibold text-white disabled:opacity-40"
          >
            新建映射
          </button>
        }
      />

      <Feedback failure={failure} notice={notice} />

      {mappings.length === 0 ? (
        <EmptyState
          title="还没有对象映射"
          description="创建连接、登记并剖析数据集后，即可把 MES/ERP 表字段映射到对象属性。"
        />
      ) : (
        <div className="space-y-3">
          {mappings.map((mapping) => (
            <MappingCard
              key={mapping.id}
              basePath={basePath}
              mapping={mapping}
              datasets={datasets}
              runs={runsByMapping[mapping.id] ?? []}
              onEdit={() => openEdit(mapping)}
              active={form?.mappingId === mapping.id}
            />
          ))}
        </div>
      )}

      {form && objectType && dataset ? (
        <Panel>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h3 className="text-base font-semibold">
                {form.mappingId ? "编辑映射" : "新建映射"}
              </h3>
              <p className="mt-1 text-xs text-ink/45">
                {objectType.apiName} → {dataset.physicalRef}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setForm(null);
                resetResults();
              }}
              className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 hover:bg-ink/5"
            >
              关闭
            </button>
          </div>

          <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
            <label className="space-y-1">
              <span className={labelClass}>对象类型</span>
              <select
                className={inputClass}
                value={form.objectType}
                disabled={Boolean(form.mappingId)}
                onChange={(event) => changeObjectType(event.target.value)}
              >
                {objectTypes.map((item) => (
                  <option
                    key={item.apiName}
                    value={item.apiName}
                    disabled={
                      item.apiName !== form.objectType &&
                      mappedTypes.has(item.apiName)
                    }
                  >
                    {item.apiName}
                    {mappedTypes.has(item.apiName) ? "（已有映射）" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>数据集</span>
              <select
                className={inputClass}
                value={form.datasetId}
                onChange={(event) => changeDataset(event.target.value)}
              >
                {datasets.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} · {item.physicalRef}
                    {item.columns.length === 0 ? "（未剖析）" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>同步模式</span>
              <select
                className={inputClass}
                value={form.mode}
                onChange={(event) =>
                  setForm((current) =>
                    current
                      ? {
                          ...current,
                          mode:
                            event.target.value === "incremental"
                              ? "incremental"
                              : "full",
                        }
                      : current,
                  )
                }
              >
                <option value="full">full 全量</option>
                <option value="incremental">incremental 增量</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>批量大小</span>
              <input
                type="number"
                min={1}
                max={100000}
                className={inputClass}
                value={form.batchSize}
                onChange={(event) =>
                  setForm((current) =>
                    current
                      ? {
                          ...current,
                          batchSize: Number(event.target.value) || 1000,
                        }
                      : current,
                  )
                }
              />
            </label>
            <label className="space-y-1">
              <span className={labelClass}>主键列</span>
              <input className={inputClass} value={form.keyColumn} readOnly />
              <span className="block text-[11px] text-ink/40">
                由主键属性的源列决定
              </span>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>Watermark 列</span>
              <select
                className={inputClass}
                value={form.watermarkColumn}
                onChange={(event) =>
                  setForm((current) =>
                    current
                      ? { ...current, watermarkColumn: event.target.value }
                      : current,
                  )
                }
              >
                <option value="">不使用</option>
                {columns.map((column) => (
                  <option key={column.id} value={column.name}>
                    {column.name} · {column.dataType}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>Tombstone 列</span>
              <select
                className={inputClass}
                value={form.tombstoneColumn}
                onChange={(event) =>
                  setForm((current) =>
                    current
                      ? { ...current, tombstoneColumn: event.target.value }
                      : current,
                  )
                }
              >
                <option value="">不使用</option>
                {columns.map((column) => (
                  <option key={column.id} value={column.name}>
                    {column.name} · {column.dataType}
                  </option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>冲突策略</span>
              <select
                className={inputClass}
                value={form.conflictPolicy}
                onChange={(event) =>
                  setForm((current) =>
                    current
                      ? { ...current, conflictPolicy: event.target.value }
                      : current,
                  )
                }
              >
                <option value="source_wins">source_wins</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>同步计划</span>
              <select
                className={inputClass}
                value={form.schedule}
                onChange={(event) =>
                  setForm((current) => {
                    if (!current) {
                      return current;
                    }
                    const schedule =
                      event.target.value === "hourly"
                        ? "hourly"
                        : event.target.value === "daily"
                          ? "daily"
                          : "manual";
                    return {
                      ...current,
                      schedule,
                      scheduleEnabled:
                        schedule === "manual" ? false : current.scheduleEnabled,
                    };
                  })
                }
              >
                <option value="manual">manual 手动</option>
                <option value="hourly">hourly 每小时</option>
                <option value="daily">daily 每日</option>
              </select>
            </label>
            <label className="space-y-1">
              <span className={labelClass}>启用计划</span>
              <span className="flex h-[42px] items-center gap-2 rounded-lg border border-ink/15 bg-white px-3">
                <input
                  type="checkbox"
                  checked={form.scheduleEnabled}
                  disabled={form.schedule === "manual"}
                  onChange={(event) =>
                    setForm((current) =>
                      current
                        ? { ...current, scheduleEnabled: event.target.checked }
                        : current,
                    )
                  }
                />
                <span className="text-xs text-ink/50">
                  {form.schedule === "manual"
                    ? "选择小时/每日后可启用"
                    : "由后台 worker 到期入队"}
                </span>
              </span>
            </label>
          </div>

          {columns.length === 0 ? (
            <p className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
              该数据集尚未剖析，字段映射不可用。请先在上方数据集卡片执行“剖析字段”。
            </p>
          ) : null}

          <div className="mt-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-sm font-semibold">字段映射</h4>
              <button
                type="button"
                onClick={() =>
                  setForm((current) => {
                    if (!current) {
                      return current;
                    }
                    const rows = propertyRowsFor(objectType, dataset);
                    const keyRow = rows.find(
                      (row) => row.propertyName === objectType.primaryKey,
                    );
                    return {
                      ...current,
                      propertyRows: rows,
                      keyColumn: keyRow?.columnName ?? "",
                    };
                  })
                }
                className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 hover:bg-ink/5"
              >
                按列名自动匹配
              </button>
            </div>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full min-w-[52rem] text-left text-xs">
                <thead className="text-ink/40">
                  <tr>
                    <th className="py-2 pr-3 font-medium">对象属性</th>
                    <th className="py-2 pr-3 font-medium">源列</th>
                    <th className="py-2 pr-3 font-medium">转换</th>
                    <th className="py-2 pr-3 font-medium">枚举映射</th>
                    <th className="py-2 pr-3 font-medium">默认值</th>
                  </tr>
                </thead>
                <tbody>
                  {form.propertyRows.map((row, index) => {
                    const isKey = row.propertyName === objectType.primaryKey;
                    const isTitle = row.propertyName === objectType.titleKey;
                    return (
                      <tr key={row.propertyName} className="border-t border-ink/5 align-top">
                        <td className="py-2 pr-3">
                          <p className="font-medium text-ink/80">
                            {row.displayName}
                            {isKey ? (
                              <span className="ml-1 rounded bg-accent/10 px-1 text-[10px] font-semibold text-accent">
                                PK
                              </span>
                            ) : null}
                            {isTitle ? (
                              <span className="ml-1 rounded bg-ink/10 px-1 text-[10px] font-semibold text-ink/60">
                                title
                              </span>
                            ) : null}
                          </p>
                          <p className="font-mono text-[10px] text-ink/40">
                            {row.propertyName} · {formatDataType(row.dataType)}
                            {row.required ? " · 必填" : ""}
                          </p>
                        </td>
                        <td className="py-2 pr-3">
                          <select
                            className={`${inputClass} min-w-40`}
                            value={row.columnName}
                            onChange={(event) =>
                              updateRow(index, { columnName: event.target.value })
                            }
                          >
                            <option value="">不映射</option>
                            {columns.map((column) => (
                              <option key={column.id} value={column.name}>
                                {column.name}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="py-2 pr-3">
                          <select
                            className={`${inputClass} min-w-32`}
                            value={row.transformKind}
                            onChange={(event) =>
                              updateRow(index, {
                                transformKind: event.target.value,
                                enumMappingText:
                                  event.target.value === "enum"
                                    ? row.enumMappingText || "{}"
                                    : row.enumMappingText,
                              })
                            }
                          >
                            {TRANSFORM_KINDS.map((kind) => (
                              <option key={kind.value} value={kind.value}>
                                {kind.label}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="py-2 pr-3">
                          {row.transformKind === "enum" ? (
                            <textarea
                              className={`${inputClass} min-h-16 min-w-48 font-mono text-[11px]`}
                              value={row.enumMappingText}
                              onChange={(event) =>
                                updateRow(index, {
                                  enumMappingText: event.target.value,
                                })
                              }
                              placeholder={'{"10":"planned","20":"released"}'}
                            />
                          ) : (
                            <span className="text-ink/25">—</span>
                          )}
                        </td>
                        <td className="py-2 pr-3">
                          <input
                            className={`${inputClass} min-w-28`}
                            value={row.defaultValueText}
                            onChange={(event) =>
                              updateRow(index, {
                                defaultValueText: event.target.value,
                              })
                            }
                            placeholder="JSON 或文本"
                          />
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {form.linkRows.length > 0 ? (
            <div className="mt-6">
              <h4 className="text-sm font-semibold">出向关系</h4>
              <p className="mt-1 text-xs text-ink/45">
                只映射从当前对象出发的外键；入向关系由同一条边自动派生。
              </p>
              <div className="mt-3 space-y-2">
                {form.linkRows.map((row, index) => (
                  <div
                    key={row.linkType}
                    className="flex flex-wrap items-center gap-3 rounded-xl border border-ink/10 bg-ink/[0.015] px-3 py-2"
                  >
                    <label className="flex items-center gap-2 text-xs font-medium">
                      <input
                        type="checkbox"
                        checked={row.enabled}
                        onChange={(event) =>
                          updateLink(index, { enabled: event.target.checked })
                        }
                      />
                      {row.displayName}
                      <span className="font-mono text-[10px] text-ink/40">
                        {row.linkType}
                      </span>
                    </label>
                    <label className="flex items-center gap-1.5 text-xs text-ink/50">
                      源属性
                      <select
                        className={`${inputClass} w-40`}
                        value={row.fromProperty}
                        disabled={!row.enabled}
                        onChange={(event) =>
                          updateLink(index, { fromProperty: event.target.value })
                        }
                      >
                        {form.propertyRows.map((property) => (
                          <option key={property.propertyName} value={property.propertyName}>
                            {property.propertyName}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="flex items-center gap-1.5 text-xs text-ink/50">
                      目标属性
                      <input
                        className={`${inputClass} w-36`}
                        value={row.toProperty}
                        disabled={!row.enabled}
                        onChange={(event) =>
                          updateLink(index, { toProperty: event.target.value })
                        }
                        placeholder="目标主键"
                      />
                    </label>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          <div className="mt-6 flex flex-wrap items-center gap-2 border-t border-ink/5 pt-4">
            <button
              type="button"
              onClick={save}
              disabled={pending || columns.length === 0}
              className="rounded-lg bg-accent px-4 py-2 text-sm font-semibold text-white disabled:opacity-50"
            >
              {pendingAction === "save" ? "保存中…" : "保存映射"}
            </button>
            <ActionButton
              label="校验"
              busy={pendingAction === "validate"}
              disabled={pending || !form.mappingId}
              onClick={() => runAction("validate")}
            />
            <ActionButton
              label="预览 5 行"
              busy={pendingAction === "preview"}
              disabled={pending || !form.mappingId}
              onClick={() => runAction("preview")}
            />
            <ActionButton
              label="全量同步"
              busy={pendingAction === "full"}
              disabled={pending || !form.mappingId}
              onClick={() => runAction("full")}
            />
            <ActionButton
              label="增量同步"
              busy={pendingAction === "incremental"}
              disabled={pending || !form.mappingId}
              onClick={() => runAction("incremental")}
            />
            {!form.mappingId ? (
              <span className="text-[11px] text-ink/40">保存后可校验、预览和同步</span>
            ) : null}
          </div>
        </Panel>
      ) : null}

      {validation ? (
        <Panel>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-semibold">校验结果</h3>
            <Badge tone={validation.ok ? "success" : "danger"}>
              {validation.ok ? "通过" : `${validation.issues.length} 个问题`}
            </Badge>
          </div>
          <IssueList issues={validation.issues} />
        </Panel>
      ) : null}

      {preview ? (
        <Panel>
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-base font-semibold">预览</h3>
            <Badge>{preview.rows.length} 行</Badge>
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full min-w-[48rem] text-left text-xs">
              <thead className="text-ink/40">
                <tr>
                  <th className="py-2 pr-3 font-medium">#</th>
                  <th className="py-2 pr-3 font-medium">主键</th>
                  <th className="py-2 pr-3 font-medium">Tombstone</th>
                  <th className="py-2 pr-3 font-medium">数据</th>
                  <th className="py-2 pr-3 font-medium">问题</th>
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((row) => (
                  <tr key={row.rowNumber} className="border-t border-ink/5 align-top">
                    <td className="py-2 pr-3">{row.rowNumber}</td>
                    <td className="py-2 pr-3 font-mono">{row.primaryKey ?? "—"}</td>
                    <td className="py-2 pr-3">{row.tombstone ? "是" : "—"}</td>
                    <td className="py-2 pr-3">
                      <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all rounded bg-ink/[0.03] p-2 font-mono text-[10px] text-ink/65">
                        {JSON.stringify(row.data, null, 2)}
                      </pre>
                    </td>
                    <td className="py-2 pr-3">
                      {row.issues.length === 0 ? (
                        <span className="text-emerald-700">—</span>
                      ) : (
                        <span className="text-rose-700">{row.issues.length} 个</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}

      {syncRun ? (
        <Panel>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-base font-semibold">同步结果</h3>
            <div className="flex items-center gap-2">
              <StatusBadge status={syncRun.status} />
              <Link
                href={`${basePath}/integrations/runs/${encodeURIComponent(syncRun.id)}`}
                className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-white"
              >
                查看运行详情
              </Link>
            </div>
          </div>
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="读取" value={syncRun.stats.read} />
            <Stat label="新建" value={syncRun.stats.created} />
            <Stat label="更新" value={syncRun.stats.updated} />
            <Stat label="跳过" value={syncRun.stats.skipped} />
            <Stat label="删除" value={syncRun.stats.deleted} />
            <Stat label="错误" value={syncRun.stats.errors} tone={syncRun.stats.errors ? "danger" : "neutral"} />
            <Stat label="关系新建" value={syncRun.stats.linksCreated} />
            <Stat label="关系删除" value={syncRun.stats.linksDeleted} />
          </div>
          <p className="mt-4 text-xs leading-5 text-ink/50">
            watermark {syncRun.watermarkBefore ?? "—"} → {syncRun.watermarkAfter ?? "—"}
            {syncRun.stats.errors > 0
              ? " · 存在行错误，watermark 未推进，修复后重试会重新读取失败行。"
              : ""}
          </p>
        </Panel>
      ) : null}
    </section>
  );
}

function MappingCard({
  basePath,
  mapping,
  datasets,
  runs,
  onEdit,
  active,
}: {
  basePath: string;
  mapping: ObjectMapping;
  datasets: Dataset[];
  runs: SyncRun[];
  onEdit: () => void;
  active: boolean;
}) {
  const timezone = useTimezone();
  const dataset = datasets.find((item) => item.id === mapping.datasetId);
  const latest = runs[0];
  return (
    <div
      className={`rounded-2xl border bg-white p-5 shadow-sm ${
        active ? "border-accent/40 ring-1 ring-accent/20" : "border-ink/10"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <p className="text-base font-semibold">{mapping.objectType}</p>
            <StatusBadge status={mapping.status} />
            <Badge tone="accent">{mapping.mode}</Badge>
            <Badge>{mapping.keyColumn}</Badge>
            <Badge tone={mapping.scheduleEnabled ? "success" : "neutral"}>
              {formatSchedule(mapping.schedule, mapping.scheduleEnabled)}
            </Badge>
          </div>
          <p className="mt-1 text-xs text-ink/45">
            {dataset?.name ?? mapping.datasetId} · {dataset?.physicalRef ?? "数据集缺失"}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {latest ? (
            <Link
              href={`${basePath}/integrations/runs/${encodeURIComponent(latest.id)}`}
              className="rounded-lg border border-ink/10 bg-white px-3 py-1.5 text-xs font-semibold text-ink/60 hover:bg-ink/5"
            >
              最近运行
            </Link>
          ) : null}
          <button
            type="button"
            onClick={onEdit}
            className="rounded-lg bg-ink px-3 py-1.5 text-xs font-semibold text-white"
          >
            编辑 / 同步
          </button>
        </div>
      </div>

      <dl className="mt-4 grid gap-2 text-xs text-ink/55 sm:grid-cols-2 lg:grid-cols-4">
        <div>
          <dt className="text-ink/40">Watermark</dt>
          <dd className="mt-0.5 font-mono text-[11px]">{mapping.lastWatermark ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-ink/40">Tombstone 列</dt>
          <dd className="mt-0.5 font-mono text-[11px]">{mapping.tombstoneColumn ?? "—"}</dd>
        </div>
        <div>
          <dt className="text-ink/40">最近同步</dt>
          <dd className="mt-0.5">{formatDateTime(mapping.lastSyncedAt, timezone)}</dd>
        </div>
        <div>
          <dt className="text-ink/40">下次计划</dt>
          <dd className="mt-0.5">
            {mapping.scheduleEnabled ? formatDateTime(mapping.nextRunAt, timezone) : "—"}
          </dd>
        </div>
        <div>
          <dt className="text-ink/40">字段 / 关系</dt>
          <dd className="mt-0.5">
            {mapping.properties.length} / {mapping.links.length}
          </dd>
        </div>
      </dl>

      {runs.length > 0 ? (
        <div className="mt-4 border-t border-ink/5 pt-3">
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-ink/35">
            最近运行
          </p>
          <ul className="mt-2 space-y-1 text-xs">
            {runs.slice(0, 3).map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-2 text-ink/55">
                <StatusBadge status={run.status} />
                <Badge tone={run.trigger === "manual" ? "neutral" : "accent"}>
                  {run.trigger === "scheduled"
                    ? "定时"
                    : run.trigger === "retry"
                      ? `重试 #${run.attempt}`
                      : "手动"}
                </Badge>
                <span>{run.mode}</span>
                <span className="text-ink/35">{formatDateTime(run.startedAt, timezone)}</span>
                <span className="text-ink/40">{formatStats(run.stats)}</span>
                <Link
                  href={`${basePath}/integrations/runs/${encodeURIComponent(run.id)}`}
                  className="font-semibold text-accent"
                >
                  详情 →
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Shared
// ---------------------------------------------------------------------------

function newForm(
  objectType: ObjectTypeIndex,
  dataset: Dataset,
  mapping: ObjectMapping | null,
  linkTypes: LinkTypeIndex[],
  objectTypes: ObjectTypeIndex[],
  mappingId: string | null = mapping?.id ?? null,
): MappingForm {
  const propertyRows = propertyRowsFor(objectType, dataset, mapping ?? undefined);
  const keyRow = propertyRows.find(
    (row) => row.propertyName === objectType.primaryKey,
  );
  return {
    mappingId,
    objectType: objectType.apiName,
    datasetId: dataset.id,
    mode: mapping?.mode === "incremental" ? "incremental" : "full",
    keyColumn: mapping?.keyColumn ?? keyRow?.columnName ?? "",
    watermarkColumn: mapping?.watermarkColumn ?? "",
    tombstoneColumn: mapping?.tombstoneColumn ?? "",
    batchSize: mapping?.batchSize ?? 1000,
    conflictPolicy: mapping?.conflictPolicy ?? "source_wins",
    schedule:
      mapping?.schedule === "hourly"
        ? "hourly"
        : mapping?.schedule === "daily"
          ? "daily"
          : "manual",
    scheduleEnabled: mapping?.scheduleEnabled ?? false,
    propertyRows,
    linkRows: linkRowsFor(objectType, linkTypes, objectTypes, mapping ?? undefined),
  };
}

function SectionHeader({
  eyebrow,
  title,
  description,
  count,
  action,
}: {
  eyebrow: string;
  title: string;
  description: string;
  count: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between">
      <div>
        <p className="text-xs font-semibold uppercase tracking-[0.22em] text-accent">
          {eyebrow}
        </p>
        <div className="mt-1 flex flex-wrap items-center gap-2">
          <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
          <Badge>{count}</Badge>
        </div>
        <p className="mt-2 max-w-3xl text-sm leading-6 text-ink/55">{description}</p>
      </div>
      {action}
    </div>
  );
}

function Feedback({
  failure,
  notice,
}: {
  failure: ActionFailure | null;
  notice: string | null;
}) {
  if (!failure && !notice) {
    return null;
  }
  if (failure) {
    const details = failure.details as MappingIssue[];
    return (
      <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
        <p className="font-semibold">
          {failure.code} · {failure.message}
        </p>
        {details.length > 0 ? <IssueList issues={details} /> : null}
        {failure.requestId ? (
          <p className="mt-1 font-mono text-[11px] text-rose-500">
            request {failure.requestId}
          </p>
        ) : null}
      </div>
    );
  }
  return (
    <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
      {notice}
    </div>
  );
}

function IssueList({ issues }: { issues: MappingIssue[] }) {
  if (issues.length === 0) {
    return <p className="mt-3 text-sm text-emerald-700">没有发现问题。</p>;
  }
  return (
    <ul className="mt-3 space-y-2 text-xs">
      {issues.map((issue, index) => (
        <li
          key={`${issue.code ?? "issue"}-${index}`}
          className="rounded-lg border border-ink/10 bg-white/60 px-3 py-2"
        >
          <p className="font-mono text-[11px] text-ink/45">
            {issue.path ?? "mapping"} · {issue.code ?? "ISSUE"}
          </p>
          <p className="mt-0.5 text-ink/70">{issue.message ?? "未提供说明"}</p>
          {issue.hint ? <p className="mt-0.5 text-ink/45">{issue.hint}</p> : null}
        </li>
      ))}
    </ul>
  );
}

function ActionButton({
  label,
  busy,
  disabled,
  onClick,
}: {
  label: string;
  busy: boolean;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="rounded-lg border border-ink/10 bg-white px-3 py-2 text-xs font-semibold text-ink hover:bg-ink/5 disabled:opacity-40"
    >
      {busy ? `${label}中…` : label}
    </button>
  );
}

function Field({
  label,
  value,
  onChange,
  type = "text",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: string;
}) {
  return (
    <label className="space-y-1">
      <span className={labelClass}>{label}</span>
      <input
        className={inputClass}
        type={type}
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </label>
  );
}

function Stat({
  label,
  value,
  tone = "neutral",
}: {
  label: string;
  value: number;
  tone?: "neutral" | "danger";
}) {
  return (
    <div className="rounded-xl border border-ink/10 bg-ink/[0.015] px-3 py-2">
      <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-ink/40">
        {label}
      </p>
      <p
        className={`mt-1 text-lg font-semibold ${
          tone === "danger" ? "text-rose-700" : "text-ink"
        }`}
      >
        {value}
      </p>
    </div>
  );
}

function describeConfig(config: Record<string, unknown>): string {
  const dsn = config.dsn ?? config.url ?? config.baseUrl ?? config.basePath;
  if (typeof dsn === "string") {
    return dsn;
  }
  const parts = [
    config.host,
    config.port,
    config.database ?? config.dbname,
    config.username ?? config.user,
  ].filter((part) => part !== undefined && part !== null && String(part) !== "");
  return parts.length > 0 ? parts.join(" · ") : "—";
}

function describeFileDataset(config: Record<string, unknown>): string {
  return `主键 ${
    typeof config.primaryKey === "string" ? config.primaryKey : "自动推断"
  }`;
}

function describeRestDataset(config: Record<string, unknown>): string {
  const parts = [
    `recordsPath ${typeof config.recordsPath === "string" ? config.recordsPath : "自动"}`,
    `主键 ${typeof config.primaryKey === "string" ? config.primaryKey : "自动推断"}`,
  ];
  if (typeof config.watermarkParam === "string") {
    parts.push(`增量参数 ${config.watermarkParam}`);
  }
  if (config.params && typeof config.params === "object") {
    const entries = Object.entries(config.params as Record<string, unknown>);
    if (entries.length > 0) {
      parts.push(
        `参数 ${entries.map(([key, value]) => `${key}=${String(value)}`).join(", ")}`,
      );
    }
  }
  return parts.join(" · ");
}