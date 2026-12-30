# Route B 免费补证源边界

2026-12-24｜本文件登记可用于补齐 Route B 事件证据的公开来源，不代表这些来源已经解除股票收益 Gate。

## 优先来源

| 来源 | 可补字段 | 当前用途 | 不能自动证明 |
|---|---|---|---|
| 上海证券交易所上市公司公告 | 证券代码、公告标题、公告时间、公告正文/附件入口 | 沪市和科创板的公告时间交叉核验 | 公告在任意收盘前已经可被策略读取、个人持有人资格、到账日和可卖日 |
| 深圳证券交易所上市公司公告 | 证券代码、公告标题、公告时间、公告正文/附件入口 | 深市和创业板的公告时间交叉核验 | 公告在任意收盘前已经可被策略读取、个人持有人资格、到账日和可卖日 |
| 巨潮资讯网 | 沪深上市公司公告索引、标题、时间、正文/附件入口 | 作为跨交易所的统一检索和哈希来源 | 供应商历史修订链、策略端当时的可见性、经济证券连续性 |

## 接入规则

1. 每条公告保存 `source_url`、抓取时间、正文/附件哈希、公告时间、证券代码和标题；同一公告的不同来源不覆盖，保留来源集合。
2. 只有来源明确给出带时分秒的发布时间，且能复核正文/附件内容时，才允许把它作为 `published_at` 候选。
3. 只有再加上“最早可执行时点”的规则（例如下一交易日开盘前可见）并通过固定样本复核，才允许生成 `available_at`；日期字段、午夜时间和实施日不能直接填充该字段。
4. 配股、送转、分红和股份变动仍需单独证明资格、到账日、到账股数和可卖日；公司层面的总股本变化不能直接记入个人账户。
5. 旧代码和新代码仍保持分离；公告标题相似或代码变更日期接近不能自动生成经济证券 ID。
6. 抓取失败、正文不可访问、时间只有日期或公告被更正时，记录为 `unresolved`，不进入股票收益回测。

## 最小实施顺序

先固定十组身份样本和 CN44 大事件样本，从两家交易所/巨潮建立公告 URL、时间和内容哈希的只读证据表；再比较 FTShare 公告字段与官方来源。只有当 `published_at`、代码连续性和事件权益字段同时有独立证据，才重新运行 Route-B Gate。

当前结论：这些来源值得接入为证据层，但不能以“网页上有公告”替代点时、公司行为或持有人权益证明。Route B 仍保持 `blocked`。

## 2026-12-26 `a-stock-quark` 可选交叉源

GitHub 项目 [a-stock-quark](https://github.com/insogao/a-stock-quark) 提供可离线下载的 A 股参考表。项目说明中的三张表对当前 Gate 有潜在帮助：

| 表 | 可用于 | 仍不能证明 |
|---|---|---|
| `reference/securities_master.parquet` | 上市/退市日、首末行情日、交易所和主表覆盖交叉核验 | 经济证券连续性、公告可见时间、持有人权益 |
| `reference/share_capital.parquet` | `ann_date`、`available_date`、`change_date` 和股本字段的点时交叉核验 | 策略端真实可见时间、个人到账/可卖权益、经济证券 ID |
| `reference/bse_code_map.parquet` | 北交所旧代码与现行代码的换码线索 | 经济证券连续性和持有人权益 |

仓库已在 `research.free_source_audit` 中登记这三张表。可选本地镜像目录由 `ASTOCK_QUARK_ROOT` 指定，默认是仓库旁的 `a-stock-quark-data/`；审计只读取文件、记录列名/行数/哈希，不下载、不写入 canonical 快照，也不解除 Route B Gate。当前机器没有这三张本地文件，因此状态仍为 `missing`。

即使文件补齐，也必须先对固定身份样本做字段语义、公告时点和权益闭环核验；`available_date` 只能作为外部参考字段，不能未经比较直接改写本项目的 `available_at`。

## 2026-12-24 FTShare 契约探针

`research/route_b_ftshare_contract.py` 只读调用 FTShare，不生成股票收益输入。对 `600518.SH` 的固定样本核验结果如下：

- `market_announcements` 可以返回公告标题、公告日期和 `url_hash`，但 `announcement_time` 为午夜日期值，不能当作盘中可见时间。
- `stock_announcements(type=stock)` 在本机探针中返回了超出请求 `20211201–20211231` 的记录；未通过服务端范围校验前，不能把该接口直接当作点时历史源。
- 相关公告正文下载返回“文件未到或不存在 (404)”；列表中的 `url_hash` 不等于正文已经可用。
- `stock_dividends_effective` 能给出登记日、除权日和上市日，但这些是公司/登记层事件，不能推出个人账户的到账股数、到账日或可卖日。

因此探针报告固定输出 `available_at_rows=0`、`holder_entitlement_rows=0` 和 `admission=false`。这次补证没有解除 Route B Gate，也没有把当前 FTShare 线上数据混入冻结回测。

## 2026-12-25 `report_announcement_list` 契约探针

CN106 固定查询 `20260714` / `600000` 的第一页 20 条记录：`stock_code` 返回 0 条；`sec_code`、`trade_code` 和无过滤都返回总数 2,129 的同一批记录，首页没有目标代码。结论是证券过滤契约未验证，不能把 SDK 接受的未知参数当成服务端过滤；该接口继续只作为证据层，Route B 保持 `blocked`。

## 2026-12-26 `a-stock-quark` 远程只读核验

公开数据说明显示，`a-stock-quark` 的参考层包括含退市证券主表、ST 区间、涨跌停价、交易日历、每日股本/市值和股本变更事件；`share_capital.parquet` 明确列出 `ann_date`、`available_date` 与 `change_date`。这使它成为当前最有价值的外部候选源，详细记录见 [`CN113.md`](CN113.md)。

当前仍不接入回测：本机没有已登记参考表的本地镜像，远程网页说明没有提供本项目可验证的文件哈希、策略端历史可见性或个人持有人权益。文件出现后只能先进入 `free_source_audit` 和固定样本证据矩阵，不能直接解除 Route B Gate。

## 2026-12-31 数据接入清单

对照项目的公开目录，后续若能取得离线镜像，除上面三张表外还应核对以下文件；它们目前都没有进入本机 canonical 数据：

| 文件 | 预期用途 | 当前状态 |
|---|---|---|
| `reference/name_history.parquet` | 历史简称和 ST/更名线索 | 未取得；不能替代经济证券 ID |
| `reference/st_history.parquet` | 历史 ST 状态区间 | 未取得；必须与决策日和禁买规则逐项核验 |
| `reference/price_limits/<YYYY>.parquet` | 历史涨跌停价 | 未取得；不能用当前规则回填历史 |
| `reference/share_capital_daily/<YYYY>.parquet` | 每日股本/市值交叉核验 | 未取得；不能推出个人账户到账权益 |
| `stock/adj_factor/<YYYY>.parquet` | 复权因子交叉核验 | 未取得；不能单独证明公司行为连续性 |
| `stock/1d/<YYYY>.parquet` | 退市股票日线交叉核验 | 未取得；不能替代 FTShare canonical 行情 |

接入顺序固定为：镜像清单和 SHA256 → 文件 schema/日期语义 → 固定身份样本 → CN43/CN44 公司行为矩阵 → `available_at` 证据 → 持有人权益证据。缺任何一层都保持 `Route B = blocked`。
