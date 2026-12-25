# CN106 事前计划：FTShare report_announcement_list 契约探针

## 问题

FTShare 的 `report_announcement_list` 文档只展示 `date` 和 `stock_code`，但 SDK 还会转发额外参数。必须确认证券过滤是否真的在服务端生效，不能因为接口返回公告或字段带有时间就把它当成历史点时 `available_at`。

## 固定规则

1. 只读查询固定日期 `20260714`、固定证券 `600000`，页码 `1`、每页 `20` 条。
2. 固定比较 `stock_code`、`sec_code`、`trade_code` 和不传代码四种请求；不扩大日期、股票或分页范围来挑选有利结果。
3. 检查响应行数、总数、公告日期、返回代码数量和目标代码数量；不修改 FTShare catalog，不保存公告正文。
4. 任何结果都不能生成 `available_at`、持有人权益、到账日、可卖日或股票收益输入。

## 验收

- 如果过滤参数不返回目标证券的纯集合，记录为服务端过滤契约失败。
- 如果请求日期不被返回记录满足，记录为日期契约失败。
- 无论探针成功与否，Route B Global Gate 保持关闭。
