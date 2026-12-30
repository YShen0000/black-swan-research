# CN116 预注册计划：Route B `available_at` 字段契约审计

## 研究问题

本机 FTShare 外部证据表是否真的提供可用于点时研究的 `available_at`，还是只有事件生效日、公告日期或接收时间？本实验只审计字段和覆盖，不运行收益回测。

## 固定输入

- 使用现有 FTShare 外部目录，不下载、不修改、不合并数据。
- 固定表：`names`、`status_change`、`risk_warning`、`suspension`、`market_announcements`、`code_change_timeline`。
- 固定十对身份样本，复用 `instrument_sample_audit.SAMPLE_PAIRS`。
- 每张表记录路径、SHA-256、行数、字段名、时间字段非空数和时间精度；不把字段语义推断为 `available_at`。

## 防未来数据规则

- 只有显式名为 `available_at` 的字段才能计入可见性覆盖。
- `effective_at`、`event_time`、`source_published_at`、`announcement_time` 和当前状态不能替代 `available_at`。
- 缺失、只有日期精度或无法验证来源顺序的记录只标记为阻塞。
- `--as-of` 只对显式 `available_at` 做机械截止；没有该字段的表保持未封存，不把其他时间字段变成可见性证据。
- 不调用股票收益、Barra、MVO、HRP、HERC、ML 或 Swan Beta 回测入口。

## 验收标准

1. 固定输入路径、文件哈希、样本哈希和字段矩阵。
2. 重复运行的字段统计和哈希一致。
3. 明确报告每张表的 `available_at` 字段和非空覆盖率。
4. 即使出现显式 `available_at`，也不能单独解除 Route B Global Gate。
5. `route_b_gate.allowed` 继续为 `false`。
6. 未来 `available_at` 尾部追加后，截止日前的统计和 Gate 结论不变。

## 产物

- 实现：`research/route_b_available_at.py`
- 字段矩阵：`research/output/cn116/fields.csv`
- 报告：`research/output/cn116/summary.json`
- 结论：`research/CN116.md`
