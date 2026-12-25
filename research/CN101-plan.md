# CN101 事前计划：本机 FTShare Route B 数据源覆盖审计

## 目的

确认本机 FTShare catalog 是否真的提供路线 B 股票回测所需的历史点时数据，而不是仅仅存在带有 `available_at` 字段的近期数据库表。

## 固定规则

- 只读 `market.sqlite3`，不修改数据库、不调用券商、不生成信号或收益。
- 固定检查 `market_events`、`fundamental_events`、`security_status_events` 和 `market_snapshots` 的实际行数与日期范围。
- `source_published_at`、`received_at`、`effective_at` 只能记录其字段语义，不能自动改写成公告可见时间、持有人权益或经济证券连续性。
- 以 Route B 既有历史起点 `2017-12-29` 作为覆盖检查边界；覆盖不足时保持 `route_b_gate.py` fail-closed。

## 验收

- 数据库缺失或表缺失时返回明确的 `missing/incomplete` 状态。
- 数据库存在时输出四类表的真实覆盖范围、原因和未来数据边界。
- 无论审计结果如何，都不能解除股票收益、Barra、HRP/HERC、ML 或 Swan Beta 的准入门槛。
