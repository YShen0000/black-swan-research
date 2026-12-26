# CN108 计划：FTShare 公告时间窗口与字段契约复核

## 问题

Route B 需要可复核的历史信息可见时间。公告接口的 `announcement_time`、证券过滤和日期窗口必须先经过契约验证，才可能进入 `available_at` 证据层。这个探针只检查接口返回边界，不把公告记录变成交易输入。

## 预注册规则

- 使用固定证券 `600518.SH` 和固定请求窗口 `2021-12-01` 至 `2021-12-31`。
- 同时请求 FTShare `market_announcements` 与 `stock_announcements`，保存原始返回的行数、时间精度和实际日期范围。
- 只把服务端实际返回完全落在请求窗口内视为 `window_respected`；不以请求参数或 SDK 方法名推断过滤生效。
- `announcement_time` 只有日期或混合精度时，不升级为公告可见时刻 `available_at`。
- 不下载公告正文，不把公告、登记日、除权日或股本变化升级为持有人权益、到账日或可卖日。
- 不导入 canonical 数据，不运行股票收益、因子、Barra、优化器、ML 或 Swan Beta 回测。

## 通过条件

本探针没有单独的 Route B 放行条件。即使窗口契约通过，仍必须证明历史发布可见性、经济证券连续性和账户级持有人权益，才能进入股票收益研究。

## 产物

- `research/route_b_ftshare_contract.py`
- `research/route_b_ftshare_contract_test.py`
- `research/output/route_b_ftshare_contract/600518_202112.json`

