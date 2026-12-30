# 策略结果合同

工作台用 `strategy-results-v1` 统一展示已经生成的策略回放。它只读取 `research/output/studio/performance/` 的已校验缓存，不生成信号、不补录未来收益，也不提交订单。

## 每条记录

每条策略记录包含：

- `key` / `id`：策略账户键和登记实验编号；
- `name` / `status`：人类可读名称和当前研究状态；
- `benchmark`：该策略实际绑定的同期账户基准，不能由前端自行猜测；
- `metrics`：费后年化、最大回撤、平均非现金仓位、策略与基准的终值差；
- `registry`：所属研究分支、baseline、数据快照、评估窗口、当前决策和下一步；
- `series`：从策略实际起点开始的共同日期、策略净值和 benchmark 净值。

## 对齐规则

服务端在返回前检查：

1. 策略和 benchmark 起点相同；
2. 两条净值曲线长度相同；
3. 曲线长度等于交易日序列从起点到开发集结束的长度；
4. 回放源文件哈希仍与缓存一致。

任一条件失败，接口返回错误，首页不会把不同时点或不同费用情景的曲线画在一起。

## 接口

```text
GET /api/strategy-results/{capital}/{scenario}
```

其中 `capital` 为 `10000`、`100000` 或 `1000000`，`scenario` 为 `base`、`stress` 或 `delay`。

原始兼容接口 `/api/performance/{capital}/{scenario}` 保留给旧页面和导出使用；新工作台首页使用结果合同接口。
