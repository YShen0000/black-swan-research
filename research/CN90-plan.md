# CN90：外部因子引擎接入边界审计

## 目的

审计相邻 `strat-factorResearch/factorlab` 是否能减少因子计算的重复开发，同时不绕过本项目的 FTShare 冻结快照、点时、身份、公司行为和 A 股执行约束。

## 固定范围

- 只读检查现有代码和已存在的本地数据，不下载新数据、不修改相邻项目。
- 评估 `load_daily`、`daily_panel`、`compute_panel`、`quality_report`、`causality_check` 和 manifest 模式。
- 不运行股票收益回测，不调因子，不解除 Route B Gate。

## 预先固定的接入规则

- 外部数据不能替代本项目 canonical FTShare snapshot。
- `daily_panel` 只能用于收盘后/次日执行，或明确截断到决策时刻的分钟数据。
- `causality_check` 只是数学因果检查，不能证明 `available_at`、供应商版本、历史成分或经济证券连续性。
- 若未来接入，必须额外绑定输入面板哈希、数据快照、`available_at` 规则、股票池版本和公司行为证据版本。

