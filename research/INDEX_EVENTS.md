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

信号时点只允许使用 `published_at` 不晚于信号的记录；未来披露的事件会被排除。没有公告可见时间、版本链或稳定来源引用时，验证器会失败关闭。

## 验证

```bash
python3 -m research.index_events \
  --events /path/to/events.csv \
  --signal-at 2024-02-07T09:30:00+08:00 \
  --instrument 510300.SH
```

这只是数据 Gate，不代表事件已经足够解释 ETF 价格，也不代表可以直接下单。通过后仍需做执行延迟、事件窗口、成本、资金档和独立样本外检验。
