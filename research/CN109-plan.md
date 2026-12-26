# CN109 计划：FTShare 公司股本与公开股东变更字段契约

## 问题

CN43/CN44 需要判断公司行为是否会改变历史持仓账本。必须区分公司层总股本、公开股东增减持记录和个人账户的配股到账/可卖权益，不能把前两者直接当成第三者。

## 预注册规则

- 固定证券 `600518.SH` 和日期 `2021-12-15`。
- 只读请求 `stock_share` 与 `stock_share_chg`，记录返回行数、列名和分页信息。
- 只把明确的个人账户、到账、结算、可卖和历史可见字段列为 holder entitlement evidence。
- 公司总股本、公开股东姓名、交易公告日和变更日只登记为 issuer/public-holder evidence。
- 不把返回记录导入 canonical 价格、因子或持仓数据，不运行股票收益回测。

## 通过条件

本探针没有单独的 Route B 放行条件。即使接口返回公司或股东记录，也必须另有个人持有人权益、到账/可卖日、历史可见时间和经济证券连续性证据。

## 产物

- `research/route_b_holder_contract.py`
- `research/route_b_holder_contract_test.py`
- `research/output/route_b_holder_contract/600518_202112.json`
