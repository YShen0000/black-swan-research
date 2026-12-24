# Route B · Identity Gate v1

## 目的

在股票因子、Barra、MVO、HRP/HERC、机器学习或 Swan Beta 股票收益回测之前，先验证历史代码变更是否具有可点时使用的经济证券连续性。代码变更本身不等于证券合并。

## 当前范围

- 冻结快照：`20261215`。
- 固定十对旧代码/新代码样本，与 `IDENTITY_SAMPLE_AUDIT.md` 相同。
- 输入：`code_change_timeline.parquet` 和 `market_announcements.parquet`，运行时保存 SHA-256。
- 只有 `status=verified`、`mapping_allowed=true` 且 `asof >= available_at` 的映射才允许进入收益回测。
- 只有代码切换、日期级标题或无法核验公告正文的样本一律隔离。

## 当前结果

运行：

```bash
python3 -m research.identity_gate
```

当前固定样本为 `10` 对，`0` 对完成经济证券连续性验证，`0` 对允许映射，`10` 对隔离。因此路线 B 仍不能进入个股收益回测；这不是模型失败，而是身份数据门尚未通过。

输出：

- `research/output/identity_gate/identity_gate.csv`
- `research/output/identity_gate/identity_gate.json`

## 防泄露规则

- 没有可用发布时间和经济连续性证据时，不生成 `available_at`。
- 回测日期早于 `available_at` 时，不能看到新代码。
- 未验证映射不能把旧代码价格、涨跌停、ST 或公司行为字段替换成新代码。
- 通过前不得用回测收益反推身份或公司行为。
