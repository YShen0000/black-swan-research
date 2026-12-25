# CN107 计划：FTShare 固定身份样本覆盖探针

## 问题

Route B 需要确认本机 FTShare catalog 是否至少覆盖固定 10 对旧/新代码样本，以及这些表是否含有可用于身份与点时研究的字段。不能把“查到行情”误写成“身份连续”。

## 预注册规则

- 只读打开本机 `market.sqlite3`，不调用交易接口、不下载、不写入 catalog。
- 对固定 10 对样本逐代码查询 `market_events` 与 `security_status_events`。
- 代码后缀仅作为查询候选；沪深使用 `.XSHG` / `.XSHE`，京市保留 `.XBJ`、`.XBSE` 和 `.XSHE` 候选，不自动选择经济身份。
- 保留零行、近期行和字段缺失；不合并旧/新代码。
- `event_time`、`source_published_at`、`received_at`、`effective_at` 不升级为公告 `available_at`。

## 通过条件

本探针没有单独的 Route B 放行条件。即使代码有行情行，也必须另有历史身份链、真实 `available_at`、持有人权益和经济证券连续性证据，才可能进入收益回测。

## 产物

- `research/route_b_ftshare_coverage.py`
- `research/output/route_b_ftshare_coverage/summary.json`
- `research/output/route_b_ftshare_coverage/coverage.csv`

