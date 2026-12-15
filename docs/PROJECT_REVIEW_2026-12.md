# Black Swan Research 项目复盘与转型说明

更新时间：2026-12-16
代码基线：`main` / `163d5c0`
A 股冻结快照边界：2026-12-15；美股 `v2/` 以其自身冻结文件和报告为准

这份文档是项目的长期复盘记录。它不替代原始 notebook，而是把原始研究、`v2` 重构、已经完成的回测、数据限制和下一阶段的策略方向集中记录下来。

## 1. 一句话结论

这个项目最有价值的发现不是“可以预测下一次黑天鹅”，而是：

> 历史黑天鹅中的相对抗跌表现，可以作为一个低下行敏感度因子，用来构建防御型股票 sleeve；但它不能单独承担市场择时、绝对损失预测或完整组合管理。

因此项目下一阶段应从单一 Swan Beta 策略转型为：

```text
多因子股票筛选
    + ETF / 股票资产配置
    + 可空仓的趋势与波动率风控
    + walk-forward 回测与真实交易工作台
```

Swan Beta 保留，但降级为一个因子，而不是整个策略的唯一逻辑。

## 2. 仓库结构

### 原始研究与训练层

- `training/MVO/`：标准 MVO2 训练 notebook，原始基线。
- `training/MVO DB/`：在 MVO2 前面增加 Swan Beta 聚类预选的 MVO DB。
- `training/Gap Testing/`：概念文档，没有实际研究内容，暂不纳入主线。
- `Projects/MVO DB/`：Swan8、Swan9、Swan10D、Swan11 的 MVO DB 实验。
- `Projects/MVO DB+Holt/`：Holt 预测与 MVO DB 结合。
- `Projects/Holt Estimation/`：对 Swan Beta 序列做 Holt 外推。
- `Projects/Gradient Matrix Test/`：测试 cluster 数量和梯度矩阵。
- `Projects/Automated Testing Scripts/`：S&P100 / S&P500 的自动运行 notebook。
- `dtw_result/`：DTW 形状相似度预选的历史结果。

这些目录是研究历史和可复现实验，不作为未来生产代码入口。原始文件保持不动。

### `v2/` 重构层

- `mvo2.py`：修复后的 MVO2 baseline。
- `swan_beta.py`：统一计算 Swan Beta、MarketDD 和 Swan 确认日期。
- `components.py`：可替换的 forecast、selection、weighting 组件。
- `experiments.py`：forecaster × weighting 组合实验。
- `walkforward.py`：逐个 Swan 的 walk-forward 评估。
- `backtest.py`：月度 / 季度持有和危机评价。
- `risk_model.py`：类 Barra 风险模型。
- `factor_experiment.py`：Barra ERC、factor min-var 等对照。
- `develop.py`：防御轨和收益轨的预注册比较。
- `strategy_search.py`：动量、趋势、轮动及组合策略搜索。
- `strategy_robustness.py`：参数、成本、决策日和四 tranche 稳健性。
- `core_search.py`：D1 core 中的 top-N、Barra min-var、Swan beta cap 对照。
- `signal_search.py` / `signal_more.py`：brake、stop、buy-back 和每日退出实验。
- `allocation.py` / `rp_robustness.py`：股票、国债、黄金配置和风险平价。
- `live.py`：当前 D1/V1 目标持仓、订单、报告和 self-check。

## 3. 原始策略的真实逻辑

原始 MVO2 / MVO DB 不是一个单纯的选股模型，而是一条压力测试驱动的组合流程：

```text
历史 Swan Beta
    ↓
K-means / Holt / DTW 预选
    ↓
根据历史市场 DD 构造未来崩盘路径
    ↓
把市场跌幅按股票 Swan Beta 注入价格
    ↓
估计收益、波动率、最大回撤、协方差
    ↓
PyPortfolioOpt MVO
    ↓
post-allocation 与 Type E 结果
```

### Swan Beta

Swan Beta 是项目自行计算的，不是 Bloomberg 直接提供的字段：

```text
个股 peak-to-trough 跌幅
--------------------------------
市场 benchmark peak-to-trough 跌幅
```

现代事件使用 `^OEX`，更早事件使用 `^GSPC`。事件窗口记录在 `data/swans.csv`。文件目前包含 Swan -4 到 Swan -1，以及 Swan1 到 Swan11，共 15 个窗口；README 中“14 个 Swan”的旧表述需要后续统一。

### MVO DB

MVO DB 在 MVO2 之前增加了低 Swan Beta 聚类预选：

1. 取过去若干次 Swan Beta；
2. 对股票的 Beta 向量做 K-means；
3. 保留中心最低的 cluster，必要时增加下一个 cluster；
4. 把预测市场跌幅乘以股票 Beta 注入价格；
5. 在注入后的价格上做 MVO。

MVO DB 的理念是合理的，但它混合了两个不同问题：

- 选出历史上相对抗跌的股票；
- 假设未来会按照历史平均路径发生一次类似崩盘。

第一个问题有实证价值；第二个问题在数据中没有足够证据支持。

## 4. MVO2 baseline 状态

MVO2 是项目的历史基石，今后继续作为不可变参考基线。`v2/mvo2.py` 保留了原始流程，但修复了：

- `P_fwd` 与 nominal / adjusted price 的价格基准错配；
- 权重与价格按 ticker 对齐错误；
- K-means 在新版 sklearn / pandas 下的崩溃；
- 缺失数据填补错误；
- 半年和一年收益窗口重复使用的问题；
- 周波动率年化错误；
- rebalance 当日收益漏计；
- optimizer 无解时的 fallback；
- ETF、指数和股票列混淆。

修复后的 Swan9 参考 PR 约为 0.2225。这个结果的意义是“历史 baseline 可以复现”，不是“原始 MVO 已经是好策略”。

## 5. 已完成的核心实证发现

### 5.1 Crash injection 不是主要收益来源

在统一数据和 walk-forward 回测中，加入或移除 crash injection 对长期结果的影响很小。真正贡献防御效果的是低 Swan Beta 的股票预选，而不是人为构造的未来价格路径。

### 5.2 Swan Beta 更适合横截面排序

Swan Beta 可以帮助回答：

> 哪些股票在历史市场大跌中相对更抗跌？

它不能稳定回答：

> 下一次崩盘何时发生？市场会跌多少？我的组合会精确跌多少？

预测的 portfolio Swan Beta 大致在 0.4 左右，但实际下一次事件的组合 Beta 可以从约 0.1 到 0.8，绝对损失预测不够稳定。

### 5.3 简单 blend 比复杂机器学习更可靠

当前最稳定的选股分数是：

```text
0.5 × 最近 5 次 Swan Beta 平均
+ 0.5 × 最近 1 年市场 Beta
```

Ridge、Random Forest、Holt 等没有在两个 universe 和不同子区间中稳定超过这个简单 blend。样本中的 Swan 事件数量太少，复杂模型很容易把事件差异当成规律。

### 5.4 inverse-vol 比复杂优化更稳定

已测试：

- 原始 MVO；
- sample min-var；
- Barra factor ERC；
- Barra factor min-var；
- HRP；
- HERC。

目前没有证据证明这些优化器能稳定超过简单 inverse-vol。Barra 风险模型对风险预测有一定改善，但转化为 realized return / Sharpe 的效果不稳定，且通常带来更高换手、更少股票和更强集中。

因此 Barra 目前最适合用于：

- 风险解释；
- 暴露监控；
- 行业 / 规模 / 动量 / 波动率约束；
- 组合诊断。

不应默认替换 inverse-vol。

### 5.5 纯股票策略无法达到低回撤目标

低 Swan Beta 股票组合仍然是股票组合。历史上纯股票最大回撤约 35%–45% 并不意外。

要把最大回撤压到 15%–20% 左右，必须加入：

- IEF / SHY 等现金或国债资产；
- GLD 等与股票不同的资产；
- 趋势或波动率风控；
- 必要时允许现金仓位。

### 5.6 Swan β 的增量信息没有通过

CN28 先检查了危机历史的可比性：历史上只有 5 场可识别市场危机，其中峰值前具备足够股票历史的危机更少；去掉 2020 年评价期，不等于去掉了 COVID 对 Swan 历史输入的依赖。

CN29 在普通月份内控制 `RV60` 和普通市场 β，再检验 Swan β 的横截面残差。完整历史 77 个月的控制后偏秩相关为 `-0.029`；同池去除疫情危机输入后为 `-0.070`，高残差组相对低残差组的下月平均跌幅差约为 `-1.00` 个百分点。结果没有证明稳定、可独立交易的下行风险增量。

因此 Swan β 降级为历史研究变量或候选辅助特征，暂不进入选股、Barra、MVO、HRP、HERC 或组合级风险约束。`RV60` 仍保留为风险排序对照，但不把风险排序能力误称为收益预测能力。

### 5.7 红利分支被数据准入否决

CN30 审计本机 FTShare 分红快照：55,530 条正现金记录中有 34 组同证券、同除权日的金额冲突，其中 18 组报告期相同、16 组报告期不同；数据没有公告时刻、到账日、取消状态和完整修订链。`freeze.py` 已改为遇到重复事件直接停止，不再静默取最大金额。

这意味着红利个股研究当前不能安全地使用“历史股息率”或把最终快照当作当时可见信息。红利 ETF 仍可作为独立可执行基准，但必须单独审计上市历史、复权和资金档整手约束。

## 6. 当前 D1 / V1 状态

当前 `v2/live.py` 的 live 逻辑是：

### Core

总资金的 50% 放入 core，core 内部为：

- 70%：R1 Swan Beta 股票 sleeve；
- 15%：IEF；
- 15%：GLD。

### Rotation

总资金的另外 50% 做 ETF 轮动：

- `SPY`, `EFA`, `EEM`, `VNQ`, `DBC`, `IEF`, `TLT`, `GLD`；
- 按 3 / 6 / 12 个月平均收益排序；
- 价格低于 10 个月均线时不持有；
- 每个 tranche 选择最强的 3 个；
- 月末和月内第 5、10、15 个交易日分成四批决策。

### V1 volatility brake

- SPY 20 日年化波动率超过 30%：core 股票切到现金；
- 重新低于 20%：恢复 core 股票；
- IEF、GLD 和 rotation 不受该 brake 影响；
- 每个收盘日检查，状态变化时才需要交易。

2005–2026 回测中，当前 V1 大约得到：

- 年化收益：9.4%；
- Sharpe：0.98；
- 最大回撤：13.4%；
- 每年约 1 次 brake 切换。

这已经是目前 repo 内较合理的候选组合，但仍然是历史回测，不应当直接当作未来收益承诺。

## 7. 目前的主要数据限制

### 7.1 数据时间边界

美股 `v2/` 价格数据止于其各自冻结文件的日期；A 股研究使用独立的 FTShare 冻结快照，当前边界为 2026-12-15。不同数据集不合并成一个“全期”结果。

### 7.2 Survivorship bias

虽然已加入 point-in-time S&P500 membership，但 Yahoo 对早期退市股票的价格覆盖不足。早期覆盖率明显低于近期，因此历史结果仍有 survivorship bias。

### 7.3 原始分析师目标价

`optdata_MVO2.xlsx` 的 `P_fwd` 存在日期不明确和 look-ahead 风险，不能再作为未来多因子系统的基础输入。

### 7.4 A 股数据层已建立，但研究范围仍受准入限制

当前已有 FTShare 冻结流程、日线/复权因子、停牌、风险警示、历史股票池、限价补充、分时快照和本地研究工作台。数据入口和研究规则集中在 `research/FRAMEWORK.md`、`research/branches.json`、`research/routes.json` 和 `research/studio.py`。

但这不是“全 A、全字段、可直接实盘”的数据层：当前股票样本是按年末成交额前 80 的历史小池，历史限价覆盖不完整，财报版本、行业时点映射、分红身份和到账时间仍有缺口。因此只能先做价格/执行可审计的分支，不能把六只 ETF 或历史小池的结果外推为全市场多因子结论。

## 8. 转型后的策略定义

从现在开始，项目不再把“黑天鹅预测”作为唯一目标，而采用以下目标函数：

```text
在 A 股股票和 ETF 的 long-only / 可空仓约束下，
优先控制最大回撤和极端损失，
其次追求稳定的长期复合收益，
并且所有信号必须 point-in-time、可解释、可重复。
```

### 8.1 多因子股票层

第一版候选因子：

- Swan Beta：历史大跌相对敏感度；
- 市场 Beta / downside Beta：普通和下行市场敏感度；
- 低波动 / 波动率稳定性；
- 中期动量；
- 趋势状态；
- 行业相对强弱；
- 规模与流动性；
- 在数据可获得且 point-in-time 可靠后，再加入质量、盈利、估值和盈利修正。

第一版不直接使用黑盒机器学习，不直接把所有因子线性相加后追求历史最高收益。因子先做独立 rank IC、分组收益、危机表现和稳定性测试，再决定组合方式。

### 8.2 ETF / 股票配置层

允许持有：

- A 股宽基 ETF；
- 行业 ETF；
- 债券 ETF / 货币类工具；
- 黄金或其他低相关 ETF（若账户和数据可用）；
- 个股。

允许空仓，但空仓必须由预先定义的规则触发，而不是事后根据回撤手工决定。

### 8.3 风险控制层

候选机制：

- 指数趋势过滤；
- 市场波动率 brake；
- 市场宽度 brake；
- 股票 sleeve 的最大 Beta / 最大行业暴露；
- 组合级目标波动率或回撤响应；
- 交易成本、换手和最小成交额约束。

最终只保留经过 walk-forward 和跨阶段验证的规则。

## 9. 研究系统的工作台

当前已在原始 notebook 之外建立独立的本机工作台（`python3 -m research.studio`，默认 `127.0.0.1:8876`）。它的研究职责是每次运行都留下：

- 数据版本和截止日期；
- universe 和 point-in-time membership；
- 因子定义与参数；
- 每次 rebalance 的候选池、因子值和最终持仓；
- 日收益、换手、成本、行业和因子暴露；
- 回撤、危机区间和空仓时间；
- walk-forward train / validation / test 分段；
- 运行日志和可复现配置。

建议的未来目录：

```text
research/
  config/          # 预注册参数
  data/            # A股数据适配与快照索引
  factors/         # 因子定义和单因子测试
  strategies/      # 股票、ETF、组合策略
  backtest/        # walk-forward、成本和评价
  reports/         # HTML / CSV / 图表
  live/            # 本地个人账户文件，不提交公开仓库
```

工作台目前是研究和复盘平台，不是券商下单系统；它不保存个人账户、不会自动下单，也不会把探索配置自动批准为正式策略。下一阶段若扩展到纸上交易或实盘辅助，必须另外增加账户、订单、权限和人工确认边界。

## 10. 后续开发原则

1. `MVO2` 是历史基线，不改其历史含义；新方法全部与它对照。
2. 原始 `training/` 和 `Projects/` notebook 不改，只在新目录开发。
3. 每个新规则在看结果前固定参数和评价标准。
4. 不针对 COVID 调参，必须同时检查多个历史阶段和多个危机。
5. 先证明数据没有未来信息，再比较模型。
6. 先做单因子和组件消融，再做多因子组合。
7. 先用简单、可解释、低换手的方法，再考虑 MVO、HRP、HERC 或机器学习。
8. 以最大回撤、尾部损失、恢复时间和换手为主要风险指标，不只看 CAGR。
9. 小资金版本必须考虑整股、最小成交额、佣金和 ETF 流动性。
10. 公开 repo 不上传个人持仓、资金、订单和账户信息。

## 11. 本阶段需要确认的事实

为了开始 A 股系统开发，下面这些是唯一会改变底层架构的问题：

1. FTShare SDK 是否允许当前账户获取日线复权价、成交量、指数 / ETF、行业和停牌数据。
2. 第一版 A 股股票池是全 A、沪深300、中证500、中证1000，还是宽基 ETF + 个股混合。
3. 1 万元测试账户是否允许 ETF 和个股混合、是否支持碎股 / 零股以及最低交易金额。
4. 50–100 万实际运行时，是否允许使用货币基金、短债 ETF 或国债 ETF 作为现金替代。
5. 回测的交易成本、滑点、印花税和卖出限制是否按照你的券商实际费率设置。

如果这些信息暂时不完整，默认方案是：沪深300 + 中证500 + 主要宽基 / 债券 ETF，月度调仓，允许现金，先用保守交易成本和不可交易过滤做研究。

## 12. 当前判断

项目不应该继续被定义为“一个用 MVO 找出黑天鹅赢家的策略”。更准确的定义是：

> 一个以尾部风险控制为第一目标、以 Swan Beta 为其中一个防御因子、同时结合多因子选股、ETF 配置和可空仓风控的长期量化资产配置系统。

这个转型有明确的实证依据：Swan Beta 的横截面排序有价值，但 crash injection、绝对损失预测和复杂优化没有显示出稳定增益。未来系统应把研究重点放到数据质量、A 股因子有效性、组合层风控和可执行性上。
