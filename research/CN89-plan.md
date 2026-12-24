# CN89：Route B 权益证据整理层

## 目的

把 CN44 的 15 个大公司行为事件、固定 10 组证券代码变更样本，以及现有 FTShare / `external/free` 数据整理成统一证据表。该节点只解决“证据有哪些、哪些字段仍缺失”，不改变 Route B Gate，也不产生股票收益结论。

## 预先固定的规则

- 只使用仓库已经存在的 `cn44/large.csv`、固定身份样本审计和现有 Parquet。
- `effective_date` 不自动变成 `published_at` 或 `available_at`。
- 没有持有人资格、实际到账股数、到账日、可卖日的事件，字段保持 `unproven` 或空值。
- `rights_issue`、`share_change` 只作为公司层证据，不能直接改变个人账户股数或现金。
- old/new 证券代码保持独立，禁止自动合并成一只经济证券。
- 证据不足时继续 `blocked`，不运行股票因子回测。

## 验收

- 输出字段固定且每行带 `source_path`、`source_sha256`。
- date-only 输入不生成 `published_at` / `available_at`。
- `allocation_shares` 不得由公司比例推导。
- 旧 CN40/CN43/CN44 报告和现有 Gate 不覆盖、不修改。
