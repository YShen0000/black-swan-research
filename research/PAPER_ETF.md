# ETF 纸上交易入口

这是一个只读的目标仓位/整手调整预览工具，不连接券商、不保存账户、不自动提交订单。它把研究中的 ETF-only `P0`/`P3` 规则转换成下一交易日需要人工复核的目标表。

## 冻结数据复核

```bash
python3 -m research.paper_etf \
  --asof 20261215 \
  --capital 10000 \
  --policy P3 \
  --frozen
```

`--asof` 必须是已完成交易日，并且在 `--frozen` 模式下必须对应一个已有的 `research/output/cache/<asof>/cn01.json` 和 `cn01.parquet` 快照；工具会使用该日期之前最近一个完整月末作为信号日。`--capital` 只决定资金档和可买 ETF 池，不能把不足一手的理论目标强行变成成交。输出 CSV 和 JSON 位于 `research/output/`。

## 带当前持仓预览

持仓文件只在本机使用，格式为：

```csv
symbol,qty
CASH,10000
510300.SH,0
```

```bash
python3 -m research.paper_etf \
  --asof 20261215 \
  --capital 10000 \
  --policy P3 \
  --frozen \
  --holdings live/holdings.csv
```

冻结模式只生成收盘价不变的预览；实时模式不加 `--frozen`，会只读调用 FTShare 获取历史行情和接下来交易日。无论哪种模式，都不会提交订单。人必须在下一交易日开盘前重新检查价格、涨跌停、停牌、现金和实际持仓。
