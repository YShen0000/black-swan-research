# CN91：Route B 官方公告正文响应探针

## 目的

对 CN88 生成的交易所公告 URL 候选做只读响应核验，记录 HTTP 状态、内容类型、正文哈希和是否以 PDF 开头，区分“URL 候选”与“正文可验证”。

## 固定规则

- 只访问 `disc.static.szse.cn`、`static.sse.com.cn` 和 `www.sse.com.cn` 白名单域名。
- 每个 URL 最多读取 16 MiB；不重试、不绕过验证码、不执行 PDF 内容。
- 只把 HTTP 200 且响应体以 `%PDF` 开头的结果标为 `verified_pdf`。
- 不从公告日期、响应时间或 PDF 存在性推导 `available_at`、持有人资格、到账日、到账股数或可卖日。
- 结果单独写入 `research/output/route_b_official_verify/`，不修改冻结行情和回测输入。

## 验收

- 验证器有 mock 测试，覆盖白名单 PDF、按内容哈希归档、非白名单拒绝和非候选不请求。
- 真实探针的每行保存响应哈希和失败原因；任何 unresolved 事件继续留在 Route B Gate 外。
