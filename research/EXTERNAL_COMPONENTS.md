# 外部组件接入决策

2026-12-18｜只接入能降低重复开发、且不绕过 A 股执行与点时审计的组件。

## 结论

当前不把通用量化平台替换进核心回测。核心执行仍由 `research.execution`、`research.model` 和 FTShare 冻结快照负责；外部项目只能作为研究层、组合构建层或指标层的可替换实现。

| 组件 | 当前决定 | 可接入边界 | 明确不交给它的部分 |
|---|---|---|---|
| PyPortfolioOpt | **已保留依赖，优先复用** | MVO、约束最小方差、协方差清洗的研究对照 | A 股整手、涨跌停、停牌、公司行为、现金账本 |
| Qlib | **借鉴数据/因子研究思想，不直接接入** | 未来可参考其点时特征组织和因子评估接口 | 不把 Qlib 数据当 FTShare 证据，不替代本地执行 |
| `strat-factorResearch/factorlab` | **保留为离线因子计算候选，暂不直接接入回测** | `factorlab.data.load_daily` 读取已清洗面板；`factorlab.factors.compute_panel` 和 `causality_check` 可作为因子层对照 | 不把其数据目录当本项目 canonical snapshot；不绕过身份/公司行为 Gate，不负责选股、标签或 A 股执行 |
| vectorbt | **暂不接入核心** | 仅适合作为快速信号原型或敏感性检查 | 不用于最终收益、成本、整手和限价结论 |
| Riskfolio-Lib | **暂不新增依赖** | 若风险预算路线需要，可作为 HRP/HERC/ERC 的离线对照 | 不让黑盒优化器改变资金档和交易约束 |
| QuantDinger | **只借鉴架构边界** | 任务版本、研究/执行隔离、审计清单 | 不接海外券商/加密执行，不执行任意第三方代码 |

## 接入规则

1. 新组件必须先用现有 `equal-weight` 和 `inverse-vol` 对照，不能只报告优化后的收益。
2. 外部优化器输入必须是决策日截断后的收益/因子矩阵，输出仅是非负目标权重；最终仍经过本项目的 A 股撮合器。
3. 组件版本、许可证、参数、输入哈希和输出哈希写入实验清单；外部库不能联网拉取历史数据。
4. 任何优化器失败或不可行都必须返回明确的留现/降级结果，不把约束放宽到产生不可执行权重。
5. 在路线 B 的 `CN43/CN44` 阻塞解除前，不新增股票优化实验；否则会把公司行为问题误判为组合模型问题。

## 已核实的本地可复用接口

- `strat-factorResearch/factorlab/data.py` 的 `data_root()`、`latest_clean()`、`load_daily()` 依赖显式配置的清洗数据目录；它们适合读取离线面板，不自动证明 FTShare 来源、点时可见性或证券身份连续性。
- `strat-factorResearch/factorlab/factors.py` 的 `compute_panel()` 保持因子定义和输出版本，`causality_check()` 通过“追加后续行情不得改变历史因子值”检查因果性；这些检查可以在 Route B Gate 通过后作为因子层的第二实现或交叉审计。
- 当前不把 `factorlab` 的数据加载器直接接入 `research.lab`。Canonical 数据仍是本项目带 manifest、哈希和执行约束的 FTShare 冻结快照；只有因子值对照层允许复用 `factorlab`。

### 已确认的字段与泄露边界

- `load_daily()` 可提供 `symbol`、`exchange`、`date`、OHLCV、`has_bars`、`is_suspended`、`is_partial`、`listed_days`、`limit_up`、`limit_down`、`adj_factor`、`adj_source` 等字段；其中停牌、部分交易日、上市天数和涨跌停字段对 A 股执行审计有价值。
- `daily_panel()` 使用当天第一条 `open`、最高 `high`、最低 `low`、最后 `close`、全天 `volume/amount` 聚合日线。它只能用于收盘后计算、下一交易日执行，或改为只聚合决策时刻之前的分钟数据；不能默认作为盘中/收盘前信号。
- `causality_check()` 只证明“追加更晚 bar 不改变既有因子值”，不能证明供应商没有修订历史、成分股没有回填、公告当时已经公开，或代码变更前后是同一经济证券。
- `factorlab.factors.run()` 的 manifest 记录代码、注册表、运行时和输出哈希，但接入本项目时还必须额外绑定输入面板哈希、数据快照、`available_at` 规则、股票池版本和公司行为证据版本。

## 现有环境

仓库当前已声明并安装 `PyPortfolioOpt==1.5.5`，因此无需为了路线 A/B 再引入一套新的优化依赖。`v2/` 中的 MVO2 和因子风险实验可作为方法参考，但 A 股生产研究必须复用本目录的点时、资金档和执行校验。

## 不采用的原因

- 通用回测器通常不知道 A 股的一手约束、涨跌停、停牌、ST、公司行为个人权益和 FTShare 的可见时间。
- 通用因子平台即使能计算因子，也不能证明公告修订链、历史成员和股票身份没有未来信息。
- 研究平台的目标不是多一个排行榜，而是保留失败证据、解释现金与执行损失，并能把同一规则安全地放入工作台。
