# 研究工作台总览

这份文件是研究项目的单一导航入口。它只记录已经落地、可以复核的结构和状态；候选想法、未通过的分支和未来计划仍保留在各自的 `CNxx` 记录中，不在这里混成结论。

递归研究总计划：[`RECURSIVE_PLAN.md`](RECURSIVE_PLAN.md)。任何新方向先查该计划和路线索引，再登记实验。

最新阶段复盘 / 最新校验附录：[`REVIEW_2026-12-31.md`](REVIEW_2026-12-31.md)；历史校验附录：[`REVIEW_2026-12-25.md`](REVIEW_2026-12-25.md)、[`REVIEW_2026-12-26.md`](REVIEW_2026-12-26.md)。复盘记录当前代码、工作台状态和研究结论；它们都不替代各个实验的原始复盘。Route A 当前候选选择见[`ROUTE_A_SELECTION.md`](ROUTE_A_SELECTION.md)。

当前控制面快照：`9` 个分支、`147` 个路线节点、`87` 个实验；CN82、CN117、CN118、CN120 四个 active runner 实验均已有可验证 receipt，且 Dashboard 默认按最新 receipt 展示。实验执行边界见[`EXPERIMENT_RUNNER.md`](EXPERIMENT_RUNNER.md)；CN117 是首个带 runner 声明的执行审计实验。

控制面新鲜度：首页 `/api/state` 返回控制面哈希、载入时间和 `stale`；修改路线图、实验登记或外部组件说明后，必须重启工作台，过期时禁止新实验提交和复算。

`/api/health` 也返回同一份 `control_plane` 新鲜度。日常复核应先运行 `python3 -m research.cycle`；如果 Dashboard 被标记为 `stale`，先停止使用页面并重启 `python3 -m research.studio`，不要把旧进程的 404、缓存或曲线当作当前代码结果。

晋级证据闸门：`/api/organization` 的 `provenance` 会检查候选及以上实验的固定源码、因果测试和 artifact 哈希；`causal_evidence.artifact_path` 必须是仓库内的版本化文件，系统会重新读取并核对 SHA-256；闸门阻塞时可以继续研究记录，但不能把结果标为可上线。

## 当前状态

| 层级 | 状态 | 含义 |
|---|---|---|
| 研究基建 M0 | complete | 数据快照、实验注册、资金档执行、证据登记和 Dashboard 已连接 |
| 研究工厂 M1 | active | `experiment_runner` 已有 fail-closed、hash、幂等和失败 manifest；CN82/CN117/CN118/CN120 已完成不可变 execution receipt，下一步是固定前瞻与候选淘汰闭环 |
| Route A | active | ETF/指数/风险预算候选已冻结；CN14 保留旧轮动对照，CN83 使用独立前瞻协议 |
| Route B | blocked | 股票身份、`available_at`、经济证券连续性、公司行为和持有人权益证据未闭环 |
| 组件适配 | active | PyPortfolioOpt 复用；Qlib/QuantDinger 只借鉴架构；不绕过 FTShare 和 A 股撮合 |
| 多策略融合 | planned | 只有独立机制通过历史、执行和前瞻 Gate 后才启动 |

## 系统结构

```text
FTShare / 外部交叉证据
        ↓
点时数据合同与冻结快照
        ↓
分支信号（ETF、指数、趋势、因子、红利、反转、ML、Swan β）
        ↓
目标仓位与现金预算
        ↓
公共风险约束（波动、回撤、集中度、行业、流动性）
        ↓
A 股执行器（整手、停牌、涨跌停、费用、延迟、未成交）
        ↓
账户净值、benchmark、归因、压力测试
        ↓
冻结规则后的真实前瞻 / 纸面观察
        ↓
通过独立 Gate 后才允许融合或上线
```

## 工作台能做什么

启动：

```bash
python3 -m research.studio
```

打开 `http://127.0.0.1:8876/`。首页按以下顺序组织：

如果旧实例仍占用 `8876`，不要强杀它来验证新代码；可以用隔离端口启动当前版本，再让 cycle 指向该端口：

```bash
python3 -m research.studio --port 8877
python3 -m research.cycle --dashboard-url http://127.0.0.1:8877
```

1. **策略研究台**：已接入的逐日净值、各策略绑定的 benchmark、年化、最大回撤和相对收益；不同起点的 benchmark 不混画。
2. **策略档案**：全部登记实验，包括没有逐日曲线的 blocked、candidate、rejected 分支；单条曲线直接显示年化、最大回撤和相对 benchmark，多条曲线显示曲线数量并可点击进入详细对比；无曲线的实验不会被伪造成回测结果。
3. **路线 A/B 状态**：当前阶段、下一动作、数据缺口和准入 Gate。
4. **数据与证据检查**：FTShare 快照、身份矩阵、公司行为矩阵、Route B Global Gate、384 个实际样本的分层证据审计和组织一致性。
5. **实验室与研究导图**：查看历史尝试、固定规则、停止条件和失败原因；新实验先登记再运行。

当前性能缓存经过源码指纹校验后可提供：

- `10,000 / 100,000 / 1,000,000` 元三个资金档；
- `base / stress / delay` 三种执行情景；
- 53 条性能曲线变体（分布在 19 条已登记策略线上）、对应 benchmark 和逐日 CSV 导出；
- 只有通过数据和执行边界的 ETF/指数历史候选进入正式净值页。

协作分工见 [`SUBAGENTS.md`](SUBAGENTS.md)：Heisenberg 固定负责数据与 Route B，Dirac 固定负责 Route A/执行/工作台，Tesla 负责研究方法与策略设计，Planck 负责验证、过拟合和研究治理。新任务按任务类型组队，优先复用既有角色，不重复创建临时代理。

纸面目标卡片现在同时显示目标和原因：

- ETF `P0/P3` 显示 `reason_code`，区分没有合格产品、市场状态不可用、轮动未产生目标，以及 P3 连续两个月弱势后的现金退出；
- 宽基 `B/T/CT/S/VP` 显示固定规则说明和触发状态；`VP` 明确是成交额共振代理，不是国家队持仓证据；
- 这些字段只解释冻结快照上的只读目标，不改变信号、历史净值、整手撮合或前瞻记录协议。

首页的 FTShare 快照检查还会区分“正式可用”和“不完整中间产物”。当前 `20261215` 是唯一正式完整快照；`20261223` 保留作失败/中间产物证据，不会被纸面目标或正式回放自动使用。机器可读清单见 `/api/snapshots`。

Route A 首页同时区分 FTShare catalog 和实时 endpoint 的六只 ETF 行情覆盖。当前 catalog 截至 `20261230` 为 partial（`510880.SH`、`511010.SH` 没有 catalog 行情），但 endpoint 的 `20261229–20261230` 只读探测为 healthy；实时可用不等于历史冻结快照完整，不能静默替换回测数据。

数据时钟也在首页和 `/api/health` 中显式显示：当前研究快照截止 `20261215`，运行日期为 `20261231`，相差 `16` 天。这里的 `stale` 只表示“冻结数据没有追到今天”，不是文件损坏；研究回测不会静默下载、补录或把当前日期伪装成样本内数据。需要更新时必须创建新的正式快照，并重新通过哈希、点时和执行 Gate。

Route B 的可选外部证据也会显示在首页的“免费补证源”里。当前本机相邻项目的 BaoStock 日线缓存被审计为只读交叉证据：约 220 个代码、覆盖 1997-04-10 至 2026-09-30，包含 `tradestatus` 和 `isST`；当前盘点未发现代码/文件名不一致、日期重复或乱序、非法交易状态、非正收盘价或负成交量。它不包含 `adjust_factor`、退市日期、`available_at`、持有人权益或经济证券 ID，因此不能解除 Route B Gate，也不能直接进入股票收益回测。CN109 进一步确认 FTShare 的公司股本和公开股东记录也不能替代账户级权益证据；CN110 又把特征日、决策日、执行日和未来标签边界固定成程序合约。缓存盘点不会修改源文件。

Route B 的新候选源 `a-stock-quark` 已登记为 CN113：它可能补充证券主表、ST/退市区间、涨跌停和带 `available_date` 的股本事件，但当前只有远程说明，本机尚无已哈希的参考文件。因此它是“待接入的数据证据”，不是已通过的回测数据；详细的通过条件和停止条件见 [`CN113-plan.md`](CN113-plan.md)。

CN113 现在有独立的 `research.quark_source_audit`：文件到位后会检查三张参考表的必需列、日期可解析性、上市/退市与公告/可见日顺序、重复键和时间覆盖；当前真实状态仍是三张表全部 `missing`。语义审计只说明外部文件自洽，不证明经济证券连续性、个人权益或 Route B 回测准入。

CN114/CN107 对本机 FTShare catalog 做了真实只读覆盖审计：行情从 `2021-02-25` 开始，基础面点时期间从 `20261012` 开始，证券状态事件只有 `20260714`；固定身份样本只有 `1/20` 个代码有行情、`0/20` 个有状态事件、`0/20` 个有基础面 `available_at` 行。全表的 `432,880` 条财务事件只进入证据层，不能被当成历史身份和公司行为数据库；详见 [`CN114.md`](CN114.md) 和 [`CN107.md`](CN107.md)。

## 日常复核顺序

```bash
python3 -m research.organization
python3 -m research.catalog
python3 -m research.sources
python3 -m research.health
python3 -m research.cycle
python3 -m research.route_b_gate
python3 -m research.route_b_ftshare_coverage
python3 -m research.performance
python3 -m research.forward_preflight
```

其中：

- `health` 是只读总检查，汇总下面各层的状态和下一动作；它不会生成信号、记录未来收益或提交订单；
- `performance` 首次重建后会生成轻量 `studio/performance/status.json`；它只用于加速缓存状态检查，并绑定源码哈希和账户文件元数据。当前全量重建约 24–26 秒，索引有效时重复执行 `python3 -m research.performance` 会直接跳过重放；索引失效会回退到完整净值校验并自动重建，不能把它当作结果正确性的替代；需要主动重算时使用 `--rebuild`；
- `/api/strategy-results/<capital>/<scenario>` 对已验证的 `strategy-results-v1` 做进程内只读缓存，缓存键绑定性能文件元数据、性能源指纹和实验登记哈希；任一输入变化会自动失效，不缓存未来收益、FTShare 请求或订单状态；
- `/api/state` 在工作台启动时构造并按控制面 fingerprint 缓存序列化状态；控制面变化会标记 `stale=true`，必须重启后才采用，不会把旧进程或旧状态误当作最新控制面；
- Dashboard 对大 JSON 结果仅在客户端明确声明 gzip 时压缩传输；不支持压缩的客户端收到原始 JSON，响应内容合同不变；
- 新实验先登记 runner 并用 `python3 -m research.experiment_runner run <ID>` 执行，再用 `verify` 检查 receipt；历史 `working-tree` 记录只读展示，不得补写成正式来源；
- 批量开始前先运行 `python3 -m research.experiment_runner plan`；它只读检查所有登记实验，明确 `run/reuse/blocked`，避免逐个试错和重复执行。
- 首页的“研究工厂准入预检”和只读接口 `/api/experiment-plan` 展示同一份启动时快照；控制面变化后必须重启，不能把旧准入状态当成当前结果。
- `cycle` 是只读递归控制面入口，组合 `health`、路线索引、Dashboard health 和两个前瞻 preflight，并输出下一动作；它不会 seal、生成信号、记录未来收益或提交订单；
- `cycle` 还会拒绝没有控制面新鲜度的旧 Dashboard；这条检查用于防止代码已更新但 8876 端口仍服务旧进程时误读结果。

- `organization` 只检查 `program / branches / routes / experiments / strategy_catalog` 是否一致；
- `catalog` 和 `sources` 检查数据文件、覆盖区间、哈希和来源边界；
- `route_b_gate` 决定股票收益、Barra、优化器、ML 和 Swan β 是否可以运行；
- 首页健康检查中的 `route_b_scoped_audit` 只展示实际样本的 `admit / isolate / block` 分层和 `available_at`、公司行为缺口，不改变 Global Gate，也不允许股票回测。
- `route_b_ftshare_coverage` 只读核对固定 10 对旧/新代码在本机 catalog 的行覆盖，并单独统计 `fundamental_events.available_at`；不把行情或财务事件行升级为身份连续性、公告可见性或持有人权益证据；
- `quark_source_audit --root ... --at ...` 只读核对本地 a-stock-quark 镜像的三张参考表；它不下载、不合并，也不单独解除 Route B Gate；
- `performance` 只重建已登记、已冻结的派生净值，不会产生新的信号；
- `forward_preflight` 只检查真实 CN14 是否到达合法封存窗口，不补录未来收益；窗口前可用带时区的 `--at` 做只读演练。
- `forward_cn83_preflight` 只检查 CN83 候选是否到达合法封存窗口；`forward_cn83` 只保存 CN83 月末目标，不记录未来收益。`--at` 只改变演练时钟，不改变真实封存日志。

## 纸面操作顺序

这条路径用于个人账户的只读纸面准备，不连接券商、不提交订单；实际成交仍需人工确认。

```bash
# 1. 先检查控制面、快照和 Gate
python3 -m research.health

# 2. ETF 路线：按资金档生成整手目标
python3 -m research.paper_etf --asof 20261215 --capital 10000 --policy P3 --frozen

# 3. 宽基路线：生成下一交易日的宽基目标
python3 -m research.paper_index --asof 20261215 --capital 10000 --policy VP --frozen

# 4. 若已有持仓，用 symbol,qty 和 CASH 记录复核换仓
python3 -m research.paper_index --asof 20261215 --capital 10000 --policy VP \
  --holdings /path/to/local_holdings.csv --frozen

# 5. 人工确认收盘持仓后，追加本机纸面账户快照
python3 -m research.paper_account record --day 20261215 \
  --holdings /path/to/local_holdings_with_price.csv
python3 -m research.paper_account show
```

目标输出必须人工检查信号日、下一执行日、整手数量、预计费用和现金比例；账户 CSV 需要额外提供 `price` 列，才能记录人工确认时的估值。小资金出现全现金或部分现金是合法结果，不得用小数份额、融资或不在策略池中的产品强行填满仓位。个人持仓文件和纸面账本只放本机忽略目录，不提交到公共仓库。

## 研究边界

- 历史回放、纸面目标和真实前瞻收益严格分开；
- 所有规则必须先锁定，不能根据 COVID 或单个危机窗口事后调参；
- A 股股票按整手撮合，排除北交所和 ST，允许空仓，不使用两融、杠杆或期权；
- 资金量决定实际可成交席位，理论持仓数量不是硬编码目标；
- Route B Gate 未通过前，任何股票因子或 Swan β 结果都只能作为研究草稿，不能当作策略表现；
- CN112 固定了后续股票研究的资金档、成本情景、子区间和危机窗口；合同本身不等于因子有效，也不放行 Route B；
- 外部项目只能提供可替换的研究组件或架构参考，不能替代 FTShare canonical 数据和本地执行账本；采用/拒绝边界见 [`EXTERNAL_COMPONENTS.md`](EXTERNAL_COMPONENTS.md)。

## 性能与防回归

- Dashboard 的大只读结果接口使用进程内 JSON 缓存，并绑定源文件、控制面和已验证对象身份；输入变化会失效，不能静默展示旧结果。
- 当前真实 HTTP 基准：`/api/strategy-results/10000/base` 首次约 `106ms`、热请求约 `1.88ms`；`/api/performance/10000/base` 首次约 `212ms`、热请求约 `3.00ms`。
- 不缓存动态 health、FTShare 请求、前瞻 preflight、订单和持仓状态；这些接口必须反映当前状态，不能为性能牺牲安全边界。
- 代码或控制面变化后，先跑定向测试，再跑 `python3 -m unittest discover -s research -t . -p '*_test.py' -q`，最后重启 `8877` 隔离工作台并运行 `python3 -m research.cycle --dashboard-url http://127.0.0.1:8877`。
- 发现旧错误时优先修复根因并保留失败收据；不重复运行已 blocked/retired 路线，不把历史回放、纸面目标、前瞻收益和真实下单混为一谈。

## 研究记录位置

- 总体目标、里程碑和复盘：`program.json`、`PROGRAM.md`
- 所有方向、状态、停止原因和去重边界：`ROADMAP.md`、`roadmap.json`、`roadmap.py`；动态接口为 `GET /api/roadmap`
- Route A 当前候选选择：`ROUTE_A_SELECTION.md`
- 路线和分支边界：`ROADMAP_AB.md`、`branches.json`、`routes.json`
- 实验登记和停止条件：`experiments.json`、`PROTOCOL.md`
- 组件合同和资金档：`strategy_catalog.json`、`ARCHITECTURE.md`
- 单个研究问题：`CNxx-plan.md` 与 `CNxx.md`
- 代码运行结果：`research/output/`
- Dashboard 服务：`studio.py`、`studio.html`
- 策略曲线统一接口：`STRATEGY_RESULTS.md`、`GET /api/strategy-results/{capital}/{scenario}`

每完成一个阶段，都要同时更新代码、对应 `CNxx` 复盘、`program.json` 的 `review_log`、必要的测试和 Dashboard；失败分支不删除，只标记为 `rejected` 或 `blocked` 并写明原因。
