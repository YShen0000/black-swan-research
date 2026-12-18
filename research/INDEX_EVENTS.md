# 国家队/宽基事件数据 Gate

当前仓库没有可直接用于回测的中央汇金、证金或其他国家队点时事件表，因此 `CN62` 只能作为价格压力区代理。`research.index_events` 不生成事件，只验证外部提供的事件表。

## 必需字段

CSV 或 Parquet 必须包含：

| 字段 | 含义 |
|---|---|
| `event_id` | 来源内唯一事件 ID |
| `published_at` | 市场可见时间，必须带时区 |
| `effective_at` | 申购/持仓/动作实际生效时间，必须带时区 |
| `instrument` | 冻结 ETF 宇宙中的产品代码 |
| `action` | `buy`、`sell`、`subscribe`、`redeem` 或 `hold` |
| `amount` | 可核验数量或金额，未知时只能为 0，不能猜测 |
| `source` | 来源名称 |
| `source_ref` | 公告或原始记录的稳定引用 |

空白模板见 `research/index_events_template.csv`。模板不是历史数据，不能直接用于回测；每一行都必须由可回溯的公告、基金文件或其他原始记录填充。

信号时点只允许使用 `published_at` 不晚于信号的记录；未来披露的事件会被排除。没有公告可见时间、版本链或稳定来源引用时，验证器会失败关闭。

## 验证

```bash
python3 -m research.index_events \
  --events /path/to/events.csv \
  --signal-at 2024-02-07T09:30:00+08:00 \
  --instrument 510300.SH
```

这只是数据 Gate，不代表事件已经足够解释 ETF 价格，也不代表可以直接下单。通过后仍需做执行延迟、事件窗口、成本、资金档和独立样本外检验。

## 2026-12-18 本机数据审计

只读检查本机 FTShare `market.sqlite3` 后，`market_events` 的主要内容是日线/分钟 OHLC 行情事件，没有发现中央汇金、证金或国家队公告/持仓事件表：

- `ftshare-daily-ohlc-forward-v3`：2021-02-25 至 2026-12-16，195,153 条；
- `ftshare-strategy-minute-ohlc-v1`：2026-07-15 至 2026-10-09，1,018,285 条；
- `v6-live-minute-ftshare-tencent-v1`：2026-08-26 至 2026-12-17，4,896,364 条；
- `510300.XSHG` 的完整分钟记录：2026-11-25 至 2026-12-17，仅 17 个交易日、5,061 条。

研究冻结快照中的 `cn05.parquet` 也不是连续分钟历史，而是 2018-01-02 至 2026-12-01 的 108 个调仓日、每只 ETF 每日 10 个窗口。它可以做月度策略的执行压力检查，不能支持“每天一直做 T”的长期样本外回测。`XSHG` 与研究代码中的 `510300.SH` 是同一产品的来源代码映射，进入回测前必须显式转换。
