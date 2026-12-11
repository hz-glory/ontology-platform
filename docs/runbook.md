# ODP Core 私有化运维 Runbook（10 个场景）

适用：单客户私有化部署（见[手册 11](./manual/11-private-deployment.md)）。所有命令在客户运维跳板机执行；`NAMESPACE` 默认 `odp`。

## 1. API 5xx 升高

- 症状：`OdpHighErrorRate` / `OdpSloAvailabilityBurn` 告警；`/metrics` 5xx 上升。
- 检查：`kubectl -n odp logs deploy/odp-api --tail=200`、`kubectl -n odp get pods`、`curl -fsS $API/readyz`。
- 处理：先确认 DB 连接；若为单个 Pod，删除异常 Pod 让 ReplicaSet 重建；若为发布后开始，执行 `kubectl -n odp rollout undo deployment/odp-api`。
- 升级：30 分钟未恢复 → 客户 SRE + ODP 平台值班。

## 2. 审批积压

- 症状：`OdpApprovalBacklog`（>50）。
- 检查：`/api/v1/projects/{id}/action-executions?status=pending_approval`，通知中心是否投递。
- 处理：确认审批人组/委托是否有效；紧急时由 owner/admin 在审批箱批量决策；禁止直接改库跳过审批。
- 升级：超过 SLA 2 倍 → 项目负责人。

## 3. Outbox 死信

- 症状：`OdpOutboxDeadLetters`。
- 检查：`/ontology/integrations`、执行详情页 `last_error`、Webhook 订阅日志。
- 处理：修外部系统或映射后，在详情点「重投」；确认写回表幂等不重复。
- 升级：死信 >100 或影响客户履约 → 平台值班。

## 4. Worker 停摆

- 症状：`OdpWorkerStalled`（10 分钟无 job 完成）。
- 检查：`kubectl -n odp logs deploy/odp-worker --tail=200`、`kubectl -n odp get pods -l app.kubernetes.io/component=worker`。
- 处理：检查 DB 连接与 `job_queue` 锁；重启 worker Deployment；确认 `semantic_reindex` / 自动化任务恢复。
- 升级：影响同步与动作执行 → 立即升级。

## 5. 数据库不可用 / readyz 503

- 症状：`/readyz` 503、API 大量 5xx。
- 检查：外部 PG 健康、连接池、`DATABASE_URL` Secret 是否更新。
- 处理：先恢复 PG；不要对 API 做回滚（问题不在镜像）。恢复后验证 `odp_objects_total` 正常。
- 升级：PG 属客户基础设施，按其流程升级。

## 6. 同步失败 / 数据源不可达

- 症状：同步 run 失败、失败通知。
- 检查：`/ontology/integrations` 的 run 详情与行级错误；连接 `physicalRef` / basePath 是否存在。
- 处理：修连接或 CSV 源，点「重试」；确认 CDC watermark 未被跳过。
- 升级：跨系统映射问题 → FDE。

## 7. 语义索引落后

- 症状：`OdpSemanticIndexLag`（>5000）。
- 检查：`odp_objects_total` 与 `odp_semantic_index_objects`、`job_queue` 中 `semantic_reindex` 状态。
- 处理：确认 worker 正常；必要时对重点项目手工 `POST /semantic-index/{objectType}/reindex`。
- 升级：索引持续落后 → 平台值班。

## 8. 备份失败

- 症状：备份 CronJob Failed、无新 manifest。
- 检查：`kubectl -n odp logs job/odp-backup-*`、`verify_backup`、`var/backups/` 磁盘余量。
- 处理：清理旧备份或扩容 backups PVC，手工 `make backup` 验证；确认 dump 与 storage sha256 匹配。
- 升级：超过 24h 无有效备份 → 立即升级（RPO 失守）。

## 9. 恢复演练不通过

- 症状：`var/drills/restore-*.json` 中 `status != ok` 或计数不一致。
- 检查：报告里的 `sourceStats` / `restoredStats`、`rtoSeconds`、临时库是否残留旧数据。
- 处理：演练必须使用空临时库；重跑 `ODP_DRILL_DATABASE_URL=<scratch> make restore-drill`。不在生产库演练。
- 升级：连续两次失败 → 平台值班 + 客户 SRE。

## 10. 发布/迁移失败与回滚

- 症状：迁移 Job Failed、`migration-check` 不通过、发布后就绪探针失败。
- 检查：`kubectl -n odp logs job/odp-migrate`、`make migration-check`、`kubectl -n odp rollout history deployment/odp-api`。
- 处理：停止后续工作负载应用；镜像用 `rollout undo`；数据库迁移回滚在备份恢复流程确认后执行，禁止在无备份时降级 schema。
- 升级：任何破坏性迁移 → 平台值班 + 客户 DBA。
