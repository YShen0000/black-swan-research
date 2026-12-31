# 外部数据源评估

本页只记录候选数据源的用途、证据边界和接入决定。任何候选源都必须先通过 schema、日期语义、固定样本和快照哈希审计，不能因为“有数据”就进入收益回测。

## 当前决定

| 来源 | 当前用途 | 结论 |
| --- | --- | --- |
| 本机 FTShare catalog | ETF/指数行情和本地数据审计 | 可用于 Route A；Route B 历史身份与点时证据不足 |
| `strat-factorResearch/external/ftshare` | 行情复权、停牌、风险警示、公告和代码时间线 | 作为冻结输入和证据，不自动证明 `available_at` 或持有人权益 |
| `strat-factorResearch/external/free` | 配股、股本变动、BaoStock 日线缓存 | 只做交叉核验；不能替代经济证券连续性 |
| `ashare-labs/ashare-data` | 数据层和历史视图架构参考 | 暂不接入；先审查实际快照、来源绑定和许可证 |
| `noblechang/a-share-data` | 轻量历史快照候选 | 暂不下载；先审查 manifest、退市覆盖、复权口径和点时字段 |
| `a-stock-quark-data` | 可选的证券主表/历史行情参考 | 本机未发现；不下载大型全量库，除非先证明最小子集能补 Gate 缺口 |

## 已确认的本地证据

- `research/free_source_audit.py` 当前发现 3 类可用文件：配股、股本变动、BaoStock 日线缓存。
- 这些文件能提供事件日期、股本变化、停牌/ST 和 OHLCV 交叉核验，但都不能证明历史 `available_at`、账户持有人权益、到账日、可卖日或经济证券身份连续性。
- FTShare catalog 的 Route B 审计仍从 `2021-02-25` 之后才有市场事件，显式基本面可用时间从 `2026-10-12` 开始，不覆盖股票回测要求的历史区间。

## 接入门槛

候选源只有在以下条件全部满足后，才可作为 Route B 收益输入：

1. 有明确的经济证券身份和代码变更连续性；
2. 每个决策字段有可证明的 `available_at` 或等价历史可见时间；
3. 公司行为能映射到持有人权益、到账和可卖时间；
4. 能固定快照、来源版本、哈希和样本范围；
5. 在固定样本和未来数据删除测试中通过，不改变过去已封存的结果。

## 审计命令

```bash
python3 -m research.free_source_audit
python3 -m research.route_b_source_audit
```

这两个命令都是只读审计，不下载数据、不连接券商、不解除 Route B Gate。
