# 外部组件接入决策

本文件记录已经审查过的外部项目、可复用内容和明确拒绝的边界。外部项目不能替代 FTShare canonical 数据、A 股身份证据或本地执行账本。

## 决策表

| 项目 | 采用方式 | 可以借用 | 明确不接入 |
|---|---|---|---|
| Microsoft Qlib | 架构参考 | 点时特征组织、因子评估、模型/组合/执行分层 | 不接管 FTShare 数据，不直接使用其默认股票池和历史身份 |
| QuantDinger | 架构参考 | 研究、执行、凭据和审计边界分离 | 不接海外券商/加密执行，不运行任意第三方代码 |
| `a-share-quant-sim` | 结构参考，暂不复制代码 | 一个 strategy adapter 同时服务回测、walk-forward 和 paper；失败策略日志；滚动 walk-forward 接口 | 不使用其免费行情作为 canonical；不继承其股票池、费用或生存者处理假设 |
| `QuantPilot` | 执行测试参考，暂不复制代码 | 事件驱动账本、T+1、100 股整手、下一交易日开盘成交、资金守恒和 look-ahead 测试 | 不引入 C++ 撮合核心；本项目先保持 FTShare + Python 参考撮合，避免双执行引擎漂移 |
| [`kill4rQ/A-share-backtester`](https://github.com/kill4rQ/A-share-backtester) | 报告与执行边界参考 | 将目标权重、实际成交、费用、公司行为和拒单原因拆成可审计产物 | 不接入 AKShare 行情、不继承其数据覆盖和身份假设；不作为 Route B 准入证据 |
| [`RobinHuang-SH/ai-investment-backtest-lab`](https://github.com/RobinHuang-SH/ai-investment-backtest-lab) | 防泄漏测试参考 | 明确下一交易日执行、样本外窗口和策略失败记录的最小接口 | 不接入其数据或模型；不把 AI 预测结果作为信号，不替代固定规则实验 |

## 当前工程决定

1. **数据层**仍以 FTShare 为唯一 canonical 来源；外部免费数据只能做交叉证据。
2. **策略层**继续采用统一 adapter：策略规则、回测、前瞻封存和纸面目标不能各自复制一份逻辑。
3. **执行层**继续在本仓库维护 A 股特有边界：T+1、100 股整手、涨跌停、停牌、ST/北交所过滤、最低佣金和现金守恒。
4. **验证层**吸收外部项目的有价值做法：prefix invariance、future-spike probe、同一策略路径、逐笔账本核对和失败策略归档。
5. 外部组件只有在满足许可证、输入边界、未来数据防线和测试可复现性后，才允许进入依赖；目前没有新增运行时依赖。

## 当前覆盖检查

本次审查对照现有 `research/output/cn42/orders.csv` 和 `research/output/cn42/summary.json`：

- 订单账本已经记录 `requested`、`qty`、`price`、`cost`、`status`、`limit_source`、`buy_reserved` 和 `buy_submitted`；
- 汇总已经记录拒单、调整缺口、快照指纹和 `temporal_invariance`；
- 因此外部项目建议的目标/成交/费用/拒单分层在 Route A 执行层已有实现，不再复制第二套撮合器；
- 外部项目仍不能补上 Route B 的 `available_at`、经济证券连续性或个人持有人权益证据。

## 下一步

- 将外部项目的执行测试思想整理成 Route B 的通用测试清单，但不在 Global Gate 关闭时运行股票收益回测。
- 将 `A-share-backtester` 的目标/成交/费用/拒单分层映射到现有 `cn42` 账本；只补审计字段，不引入第二套撮合引擎。
- 将 `ai-investment-backtest-lab` 的下一交易日和样本外检查作为现有测试的对照清单；若已有测试覆盖，则记录为已覆盖而不是复制代码。
- 等 Route B 的身份和公司行为证据闭环后，再评估是否把 `factorlab` 或 Qlib 的因子评估接口接到 FTShare 点时面板。
- Route A 继续使用本地统一 adapter 和 CN83-FWD1 前瞻协议。
