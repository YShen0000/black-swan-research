# CN100 计划：Route B 逐字段数据准入缺口审计

## 研究问题

在继续股票因子、Barra、ML 或 Swan Beta 回测前，能否把点时可得性、证券身份连续性和公司行为字段缺口拆成可复核的证券/事件级报告？

## 固定规则

- 只审计 CN40 实际选出的证券，不扩大股票池。
- 只读取已冻结的 FTShare、身份事件、CN43/CN44 和历史涨跌停输入。
- `available_at` 缺失、证券身份未闭合、公司行为字段缺失都只记录为缺口，不用未来字段补齐。
- 不合并旧/新代码，不把公告日、抓取日或调整因子直接当作个人可得时间。
- 继续由 `route_b_gate.py` 统一 fail-closed；本实验不能解除股票收益回测门槛。

## 输出

- 每个证券的 `admit / isolate / block` 分类。
- `available_at_missing`、`available_at_after_event`、`security_identity_missing`、`identity_interval_overlap`、`corporate_action_missing` 和 `adjustment_factor_missing` 计数。
- 每类缺口保留最多 20 条样本，便于后续补证，不生成收益或持仓结果。

## 通过与停止条件

只有所有必要事件都有可审计的 `available_at`、稳定经济证券身份和公司行为权益链，才允许重新运行股票收益回测。若只能取得代码级日期而不能证明持有人权益或历史可见性，保持阻塞，不放宽 Gate。
