# CN102 事前计划：免费 Route B 补证源能力审计

## 问题

本机 `FTShare` catalog 不能覆盖 Route B 的历史点时可见性、证券经济身份和个人公司行为权益。相邻 `strat-factorResearch/external/free` 已有 AKShare/Eastmoney 的配股与股本变动文件，另外准备了 BaoStock 的复权因子、停牌/ST 和退市日线导出脚本；需要先确认这些文件能补什么、不能补什么。

## 固定规则

1. 只读检查文件存在性、Parquet schema、行数和 SHA-256，不修改外部文件。
2. 不把公告日、登记日、调整因子、总股本变化或接收时间填成 `available_at`。
3. 不把公司层面的股本变化记成个人账户到账股数、到账日或可卖日。
4. 不运行股票收益回测，不接入因子、Barra、优化器、机器学习或 Swan β 收益结论。
5. 任何补证源都必须在独立 Route B Gate 通过后才能作为回测输入。

## 验收

- 生成结构化审计报告，列出每个文件的 provider、role、schema、行数和哈希。
- 明确 `can_supply` 与 `cannot_prove`，Route B admission 必须保持 `false`。
- 缺文件、损坏文件和完整文件都不能让 Route B 自动放行。
- 结果写入 `CN102.md`，并挂入路线图与实验注册表。
