# Route B · 公司行为异常证据矩阵

`route_b_corporate_action_matrix.py` 只整理 CN43/CN44 已生成的异常表，不重新解释价格，也不把任何公司行为自动写回收益回测。

生成：

```bash
python3 -m research.route_b_corporate_action_matrix
```

15 个大缺口会被分成证据路径：

- `halt_and_factor`：缺失日全部有停牌记录，同时复权因子可交叉核对；
- `distribution_and_factor`：有分配/股本事件和复权因子线索；
- `halt_plus_distribution_and_factor`：两类线索同时存在；
- `factor_only`：只有复权因子匹配，没有独立停牌或分配路径；
- `unresolved`：没有足够的外部证据路径。

这些名称描述“已有证据路径”，不等于事件已解决。每行仍保留 `independent_explanation=false` 和 `decision=hold_blocked`，因为还缺少可见时间、权益归属、到账/可卖语义和经济证券连续性。

同时输出 `affected_event_chain.json`，具体列出 CN44 的无前收盘价事件和影响持仓的 warning 事件。当前 600518.SH 的持仓 warning 仍需单独解释，不能用其他股票的复权或分配记录替代。
