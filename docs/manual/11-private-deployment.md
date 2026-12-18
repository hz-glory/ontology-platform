# 11 · 单客户私有化部署（阶段 B）

本章描述**单客户生产级私有化**的部署基线。平台不依赖公网 SaaS 组件：应用以容器运行在你自己的 Kubernetes 集群，数据库使用外部高可用 PostgreSQL（需 pgvector，建议 pg16+），对象存储使用客户已有的 S3/MinIO。当前章节覆盖部署与 HA 基座；备份恢复、监控告警、SLO/Runbook 在后续轮次补齐。

## 渲染清单

平台不要求本地安装 Helm。所有清单由 Python 从单一 values 文件确定性渲染：

```bash
make private-render      # 读取 deploy/private/values.yaml → deploy/generated/*.yaml
make private-validate    # 校验清单结构与 HA 基线
```

输入：`deploy/private/values.yaml`。常用字段：`namespace` / `release`、`image.python` / `image.web`、`replicaCount`、`resources`、`autoscaling`、`podDisruptionBudget`、`database.secretName`、`auth.secretName`、`ingress.host` / `tlsSecretName`、`storage.importClaimName`。输出按应用顺序编号：

| 文件 | 内容 |
| --- | --- |
| `00-namespace.yaml` | Namespace |
| `01-config.yaml` | ServiceAccount + ConfigMap |
| `02-migrate.yaml` | 数据库迁移 Job（注解 `odp.core/phase: pre-upgrade`） |
| `10-workloads.yaml` | api / worker / mcp / web 四个 Deployment |
| `20-services.yaml` | 三个 ClusterIP Service |
| `21-pdb.yaml` | PDB（api / mcp / web） |
| `22-hpa.yaml` | HPA（api / web） |
| `30-ingress.yaml` | HTTPS Ingress（`/api`、`/mcp`、`/`） |

## HA 基线

- api / worker / mcp / web 默认各 **2 副本**；`strategy: RollingUpdate`，`maxUnavailable: 0`，保证升级期间不中断。
- 每个 Pod 有 readiness/liveness 探针、资源 requests/limits、`runAsNonRoot` 与 `allowPrivilegeEscalation: false`。
- `topologySpreadConstraints` 尽量把副本分散到不同节点；PDB `minAvailable: 1` 防止节点排空时全部驱逐；HPA 在 CPU > 70% 时从 2 扩到 6。
- 数据库 URL、API 签名密钥通过 Kubernetes Secret 引用，不写入镜像或 ConfigMap。导入文件走 PVC。
- 通用 JDBC 连接器需要在自有节点/镜像额外安装 `jaydebeapi` 与对应厂商驱动 jar（如 `ojdbc11.jar`、`mssql-jdbc.jar`），并把 jar 以只读卷挂载到 `driverPath`；凭据只用 `secretRef` 指向环境密钥，不写入连接配置。OData 连接器只需 `allowedHosts` 网络可达，无需额外依赖。两者都不开放裸 SQL/任意 URL 写通道。
- 交付前按 [Runbook 第 11 节](../runbook.md#11-容量与长稳基线) 跑一次容量基线（`make benchmark`）与只读长稳（`make soak ARGS="..."`），把报告 JSON 随交付物归档。
- 升级/回滚窗口前按 [Runbook 第 12 节](../runbook.md#12-升级与回滚演练) 在独立 scratch 库跑 `make upgrade-drill`（`ODP_DRILL_DATABASE_URL` 必填，且不得指向源库），确认迁移 down/up 不丢数据后再动生产库。
- **数据驻留**：部署时设置 `ODP_DATA_REGION=<区域标识>`，并通过 `GET/PUT /api/v1/tenants/{id}/data-residency` 为每个租户声明 `dataRegion`。两者不一致时，项目/租户导出返回 409 `DATA_RESIDENCY_VIOLATION`；确需跨区域导出时由 owner/admin 显式设置 `override=true`（写审计）。未配置区域时不启用该护栏，行为与之前一致。该能力只做配置与导出拦截，不跨区域搬运数据。
- **清单贯通**：在 `deploy/private/values.yaml` 设置 `region: <slug>`（留空即不启用）后，`make private-render` 会把 `ODP_DATA_REGION` 写入 API/worker/mcp 容器环境，并给工作负载打 `odp.core/region` 标签与 `odp.core/data-region` 注解；渲染器校验区域为小写 slug，非法值直接报错。多区域部署由运维在不同集群分别渲染，平台不跨区域复制数据。

## 首次部署

```bash
# 1. 在集群中创建 Secret（示例，请用客户密钥管理方式）
kubectl -n odp create secret generic odp-database \
  --from-literal=DATABASE_URL='postgresql+psycopg://odp:PASSWORD@postgres:5432/odp'
kubectl -n odp create secret generic odp-auth --from-literal=SECRET_KEY='...'
kubectl -n odp create secret tls odp-tls --cert=cert.pem --key=key.pem

# 2. 按顺序应用
kubectl apply -f deploy/generated/00-namespace.yaml
kubectl apply -f deploy/generated/01-config.yaml
kubectl apply -f deploy/generated/02-migrate.yaml
kubectl -n odp wait --for=condition=complete job/odp-migrate --timeout=600s
kubectl apply -f deploy/generated/10-workloads.yaml
kubectl apply -f deploy/generated/20-services.yaml
kubectl apply -f deploy/generated/21-pdb.yaml
kubectl apply -f deploy/generated/22-hpa.yaml
kubectl apply -f deploy/generated/30-ingress.yaml
```

`make schema` / `make migration-check` 应在发布前通过；迁移 Job 失败时先查 `kubectl -n odp logs job/odp-migrate`，不要继续应用新版本工作负载。

## 升级与回滚

1. 在 `deploy/private/values.yaml` 修改 `image.python` / `image.web` 到目标版本标签，保留旧标签备用。
2. `make private-render` 后按上面的顺序应用；迁移 Job 用 `pre-upgrade` 阶段先执行。
3. 观察 `kubectl -n odp rollout status deployment/odp-api` 等四个工作负载；任一失败可用 `kubectl -n odp rollout undo deployment/<name>` 回滚镜像。
4. 若新版本带数据库迁移，镜像回滚前需先按迁移回滚说明处理数据库（备份恢复章节补齐后给出一键流程）。

## 备份与恢复演练

- **自动备份**：渲染出的 `03-backup.yaml` 是 CronJob（默认每天 02:00，`concurrencyPolicy: Forbid`），在 Pod 内执行 `scripts/backup.py`：pg_dump 生成自定义格式 dump，并把导入/对象存储目录打包为 `*-storage.tar.gz`；manifest 记录对象数、租户数、dump 与存档的 sha256。
- **手工备份**：`make backup`（可用 `ODP_BACKUP_DIR`、`ODP_STORAGE_DIR` 指向备份目录与存储目录），产物在 `var/backups/`；`verify_backup` 可随时校验哈希一致性。
- **恢复**：`make restore FILE=var/backups/odp-....dump`（目标库由 `DATABASE_URL` 指定）。恢复后自动跑 `verify_database`（租户/对象/已发布本体版本计数）。
- **演练**：`ODP_DRILL_DATABASE_URL=<临时库> make restore-drill` 会备份 → 校验 → 恢复到临时库 → 比对计数 → 写 `var/drills/restore-<时间>.json`，报告含 `rpoSeconds`（本次为 0，备份刚生成）与 `rtoSeconds`（实际恢复耗时）。脚本拒绝把源库当演练目标。
- **目标**：生产建议每日全量备份、保留 30 天，RPO ≤ 24h；演练 RTO 以实际报告为准，首次上线应记录基线。灾备时将备份文件复制到异地对象存储，恢复流程相同。

## 监控、SLO 与 Runbook

- API `/metrics`（及 `/api/v1/metrics`）暴露请求数、限流与按状态码计数；`/metrics/ops` 额外暴露 outbox 死信/积压、待审批、失败动作、对象数、语义索引数与 worker 最近完成时间。两者都不进入 OpenAPI。
- 告警规则在 `deploy/alerts.yml`：API 错误率/无流量/限流、SLO 可用性（99.5%）、outbox 死信与积压、审批积压、失败动作、worker 停摆、语义索引落后。Grafana 面板模板在 `deploy/grafana/odp-core.json`。
- 10 个运维场景的处理步骤见 [`docs/runbook.md`](../runbook.md)。

## 当前边界

- 外部 PostgreSQL 自身的高可用由客户基础设施负责；平台清单不包含 StatefulSet。
- 监控告警、SLO 与 Runbook 尚未纳入本章，属于阶段 B 后续轮次。
- Ingress 假设 `nginx` IngressClass 与 TLS Secret 已存在。
