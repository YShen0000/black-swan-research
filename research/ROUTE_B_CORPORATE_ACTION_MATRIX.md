# Route B · 公司行为异常证据矩阵

`route_b_corporate_action_matrix.py` 只整理 CN43/CN44 已生成的异常表，不重新解释价格，也不把任何公司行为自动写回收益回测。

生成：

```bash
python3 -m research.route_b_corporate_action_matrix
```

15 个大缺口会被分成证据路径：

- `halt_and_factor`：缺失日全部有停牌记录，同时复权因子可交叉核对；
- `share_change_and_factor`：独立股本变更表在事件日有“转增/送股上市”记录，同时复权因子可交叉核对；
- `halt_plus_share_change_and_factor`：停牌和独立股本变更线索同时存在；
- `rights_issue_and_factor`：独立配股日程覆盖事件窗口，同时复权因子可交叉核对；
- `halt_plus_rights_issue_and_factor`：停牌、独立配股日程和复权因子三条线同时存在；
- `factor_only`：只有复权因子匹配，没有独立停牌或分配路径；
- `unresolved`：没有足够的外部证据路径。

这些名称描述“已有证据路径”，不等于事件已解决。`rights_issue.parquet` 只证明公司配股日程和公司层股份变化，不证明某个账户是否合资格、是否缴款、到账日和可卖日。每行仍保留 `independent_explanation=false` 和 `decision=hold_blocked`，因为还缺少可见时间、权益归属、到账/可卖语义和经济证券连续性。

同时输出 `affected_event_chain.json`，具体列出 CN44 的无前收盘价事件和影响持仓的 warning 事件。当前 600518.SH 的持仓 warning 已有公司层股本变更交叉证据，但仍需单独证明个人权益、到账和可卖；不能用总股本增幅或 `split=1.8` 替代。

## 当前只读结果

最近一次生成使用了 `share_change.parquet` 和 `rights_issue.parquet` 两条独立补充源：15 个大缺口中 14 个有公司层行为事实，7 个能由配股日程覆盖事件窗口并与复权因子交叉核对。这个结果只减少“公司行为是否发生”的不确定性，不减少账户级权益不确定性；`independent_explanation` 仍为 `false`，所有事件仍为 `hold_blocked`。
