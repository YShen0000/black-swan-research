# 研究总控台

这是路线 A/B 的总控记录，不是某一个策略的回测报告。机器可读版本在 `research/program.json`，首页会直接读取它。

长期递归执行计划见 [`RECURSIVE_PLAN.md`](RECURSIVE_PLAN.md)。它规定研究循环、分支优先级、Gate、去重、复盘和每次 `commit → push` 的发布要求。

## 当前决策

- **基建**：已完成。研究必须经过数据快照、执行约束、实验注册、运行清单和 Dashboard。
- **工作台**：首页同时展示路线状态、历史策略曲线、benchmark、暴露归因、ETF 纸面目标和宽基指数纸面目标；纸面目标保持只读，不生成前瞻收益或订单。
- **组织一致性**：首页总控台显示 `program / branches / routes / experiments / strategy_catalog` 的只读交叉审计；接口为 `/api/organization`，发现登记漂移时先修控制面，不继续扩展策略。
- **治理闸门**：工作台检测控制面文件是否过期；组织审计额外检查候选及以上实验的固定源码、因果测试和 artifact 哈希。`causal_evidence.artifact_path` 必须指向仓库内的版本化文件，审计会重新读取文件计算 SHA-256，不能只登记一个字符串哈希。闸门阻塞时允许记录研究，但不允许晋级为可上线策略。
- **当前登记**：控制面统计以首页 `/api/organization` 和 Dashboard 当前读数为准；最近快照为 `9` 个分支、`147` 个路线节点和 `87` 个实验。CN111/CN112 已登记为因子时点与评估合同审计，CN115/CN116 分别为 Route A 暴露诊断和 Route B 可见性审计，不改变准入状态。
- **路线 A**：继续推进。历史候选已经固定，但只有真实 CN14 月末封存和未来收益留档才会增加样本外证据。
- **路线 B**：价格/交易输入层已单独审计，但整体继续补证并保持 `blocked`。没有 `available_at`、经济证券连续性和持有人权益闭环前，不运行股票收益或模型回测。
- **策略融合**：暂缓。不能把同源现金策略的平均结果当成独立分散。

## 推进顺序

1. 先在首页查看路线状态、策略净值、benchmark、现金/暴露归因和证据缺口。
2. Route A 保持 CN82/CN83/CN84 规则冻结，记录 CN14 真实月末目标和执行链。
3. Route B 只做固定样本的身份、公告可见时间、公司行为和账户权益证据；Gate 通过后才建立股票因子层。
   - CN112 已预注册三档资金、三种成本情景、固定子区间和危机窗口；不得看到结果后改评价范围。
4. 外部项目只接入明确边界内的组件：PyPortfolioOpt 已复用，factorlab 条件接入，Qlib/QuantDinger 只借鉴架构。
5. 每完成一个阶段，更新 `program.json`、相应 CN 复盘和 Dashboard；失败路径保留，不用新参数覆盖旧结论。

## 研究工厂当前边界

- `python3 -m research.experiment_runner plan` 是只读的批量准入预检，统一输出 `run`、`reuse` 和 `blocked`；它不执行策略、不写 receipt、不自动晋级。
- 只有在候选生成规则、固定评价合同和去重边界先登记后，才允许增加自动候选生成；Route B 关闭期间不得用股票回测结果伪造工厂进展。
- runner 代码升级后，仍在使用的实验必须显式 pin 到新的 release；历史 receipt 保留为历史证据，不静默复用或覆盖。

## 解释口径

以后解释任何模块，固定按以下顺序：

> 做什么 → 为什么需要 → 使用什么数据 → 如何避免泄露 → 结果说明什么 → 当前决定

详细协议见 `research/RESEARCH_PLAYBOOK.md`，系统边界见 `research/ARCHITECTURE.md`。

路线去重和分支状态见 `research/ROADMAP.md`；机器可读索引由 `python3 -m research.roadmap` 生成，首页只展示在研和关键诊断，不把历史失败分支伪装成候选。
