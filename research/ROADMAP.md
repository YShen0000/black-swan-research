# 研究路线图

这是项目的**单一方向索引**：记录走过的策略大类、当前状态、停止原因和下一步，避免重复搜索相同或相近的路径。它不复制每个实验的完整方法和结果；完整证据仍以 `CNxx-plan.md`、`CNxx.md`、`experiments.json` 和 `routes.json` 为准。

## 当前快照

- **当前主线**：先维护点时数据、整手执行、现金账和资金适配；Route A 继续前瞻观察，Route B 股票研究保持失败关闭。
- **首页展示**：只显示 `active`、`baseline`、`forward_observation` 和最近的 `diagnostic`；被拒绝、阻塞和旧策略保留在路线图与原始复盘中，不挤占首页。
- **动态索引**：运行 `python3 -m research.roadmap`，生成 `research/roadmap_index.json`。它从 `branches.json`、`routes.json`、`experiments.json` 自动汇总当前数量、状态、路线节点和实验索引。
- **机器接口**：工作台提供只读 `GET /api/roadmap`，不会生成信号、收益或订单。
- **控制面新鲜度**：`GET /api/state` 返回控制面哈希与 `stale`；路线图、实验登记或外部组件说明发生变化后，必须重启工作台，过期缓存不会允许新实验提交或复算。
- **晋级证据闸门**：组织审计额外输出 `provenance`；`candidate` 及以上状态必须固定源码，且 `temporal=true` 必须绑定已验证的因果测试与 artifact SHA-256，否则只能观察，不能晋级。

## 方向地图

| 大类 | 当前状态 | 核心结论 | 下一步 |
|---|---|---|---|
| core 数据与交易验证 | active | 数据和撮合正确性先于模型收益 | 维护公共 Gate 和资金档执行 |
| trend 趋势与轮动 | forward_observation | 低回撤必须拆出现金贡献 | 固定 CN82/CN83/CN84，积累 CN14 前瞻 |
| factor 多因子与因子库 | blocked | Swan Beta/Barra/优化器受 Route B Gate 阻塞 | 补 `available_at`、身份、公司行为、持有人权益 |
| dividend 红利与现金流 | blocked | 字段和公告可见性尚未形成点时闭环 | 等历史版本链补齐 |
| reversal 反转与流动性 | deferred | 尚未形成独立执行合同 | 不提前扫参数 |
| learning 机器学习增量 | deferred | 模型不是当前瓶颈 | 先固定特征、标签和盲测协议 |
| risk 风险预算与防御 | forward_observation | 风险预算有效不等于 alpha | 保留 CN99/CN115 诊断 |
| blend 多策略融合 | deferred | 同源现金策略不能伪装成分散 | 等独立子策略过 Gate |
| index 指数跟踪与交易机制 | active | ETF 是小资金基准，放量只是代理 | 保留 CN60/CN62/CN64，补事件/分钟链 |

## 关键主线

- `MVO2`：原始 Swan Beta/MVO2 基线，保留为历史基准。
- `SWAN_BETA`：从独立策略降级为风险/选股因子候选，不再假设单独产生稳定超额。
- `D0_R1`：纯股票防御/收益双轨，已被回撤和收益结果取代。
- `BARRA_HRP_HERC`：方法上仍有价值，但在 Route B Gate 通过前不报告股票收益结论。
- `CN83_CN115`：拆分动量选择和现金/暴露贡献，只是诊断线。
- `CN14`：规则冻结后的真实前瞻观察，不用历史回放替代。
- `CN99`：小资金整手执行诊断，不是信号。
- `CN120`：固定多日重试执行审计；平均目标缺口改善但逐场景不稳定，保留为执行组件候选，不改变 CN82/CN83 信号。
- `CN117/CN118`：不可变 runner receipt 已验证，订单级执行审计和全历史执行矩阵已完成；结果只说明整手/现金/未成交约束，不等于收益或上线证据。
- `CN83-FWD1`：修复前瞻封存的暖机边界；早期月末在动量和 60 日波动率历史不足时跳过，成熟月末仍按冻结规则计算。preflight 对 FTShare SDK/HTTP 异常 fail-closed 为结构化 `blocked`，并保留服务端 `retry_after_seconds`；封存验证当前等待临时访问限制解除，未生成未来收益或订单。
- `ROUTE_B_GATE`：股票收益研究的总闸门，当前 blocked。
- `PROVENANCE_REVIEW`：记录 registry 中未固定源码和缺失时间因果证据的晋级边界；历史记录不改写，候选必须通过机器 provenance gate。
- `CN116`：审计六张 FTShare 外部证据表的 `available_at`；当前没有显式字段，Route B 继续 blocked。
- `INDEX_VOLUME`：宽基放量共振代理，不等于国家队事实。

## 2026-12-31 增量复盘：性能缓存与 Dashboard 曲线
- **事实**：`cn83.py` 的暖机边界修复使旧性能缓存的源码 hash 失配；原有 `9` 个缓存全部被 `cache_status` 正确拒绝。
- **修复**：运行 `python3 -m research.performance`，用当前源码和冻结本地输入重建 `1万/10万/100万 × base/stress/delay`，`9/9` 通过 `cache_status` 和 `read`。
- **结果**：Dashboard `performance.coverage()` 恢复 `19` 条有效策略曲线；P3 的历史回放仍保持低于 P0 的回撤，但不改变 `future_returns_recorded=false` 和 Route B `blocked` 的准入结论。
- **决定**：结果版本绑定问题已关闭；不重复搜索 CN82/CN83 相近参数，继续等待 CN14 真实前瞻封存。

## 2026-12-31 增量复盘：CN83 封存边界修复
- **事实**：`forward_cn83.target()` 原先只把信号日前的 200 个交易日传给 `cn83.plans()`；`month_end_signals()` 需要看到下一个交易日才能确认月末，导致 `20261231` 在真实封存时无法从固定计划中取出。
- **修复**：计划构建现在传入 `sessions + days[1:]` 作为日历边界，但价格面板仍严格截止于信号日；更新 `CN83_FORWARD.lock.json`，保持源码指纹校验有效。
- **验证**：`research.forward_cn83_test`、语法检查、`git diff --check` 和 research 全量单元测试均通过；新增回归覆盖真实 `cn83.plans()` 识别截止月末。
- **边界**：真实封存未生成 receipt。FTShare 随后返回 HTTP 403 临时访问限制并要求等待约 21 小时；系统保持 `future_returns_recorded=false`，没有订单或未来收益写入。解除限制后只需重新运行 preflight，再运行 seal，禁止连续重试。

## 不重复研究规则

1. CN82/CN83 不再搜索相近均线、动量窗口或波动窗口，除非出现新的数据、执行或可证伪机制。
2. Route B Gate 未通过前，不运行股票收益、Barra、MVO、HRP、HERC、Swan Beta 或 ML 的正式回测。
3. 新变体必须在看到结果前固定规则，并同时报告双子区间、剔除 2020、固定危机窗口、三档资金和成本压力。
4. 低回撤必须同时报告现金比例、实际风险暴露和机会成本，不能把空仓贡献写成 alpha。
5. 被拒绝的路径不删除；只有数据、定义或执行边界发生实质变化时才重开，并在新实验中引用旧节点。
6. 多策略融合必须先证明子策略机制独立，不能把同源现金策略平均后当作分散。
7. 国家队结论必须有可验证的事件链；成交额放量只能写成代理信号。

## 2026-12-31 增量复盘：性能校验路径
- **事实**：性能缓存的每次 `read()` 都会重新计算同一组归档和源码哈希；`cache_status()` 会对 `3` 档资金 × `3` 个情景重复触发这组工作。
- **修复**：`research/performance.py` 按文件路径、修改时间和大小缓存当前进程内的内容哈希；文件元数据变化时自动重算，保留源码或归档变更即使缓存失效的语义。
- **验证**：新增 `research/performance_test.py` 回归；冷调用计算 `48` 个哈希，第二次调用累计仍为 `48` 个；全量 research 测试 `381` 项通过。
- **边界**：该优化只减少重复校验，不改变净值结果、策略规则或准入状态；性能瓶颈若仍存在，应先测量 JSON 校验和策略重放，不盲目增加缓存层。

## 2026-12-31 增量复盘：性能 payload 校验缓存
- **事实**：剖析显示 Dashboard 一次冷请求会重复读取 `18` 次性能 payload，主要耗时在 `9` 次大 JSON checksum，而不是源码哈希。
- **修复**：`research/performance.py` 只缓存已经通过 payload checksum、源码哈希和本金/情景校验的结果；文件 inode/修改时间/大小或源码哈希变化时自动失效，错误 payload 不进入缓存。
- **验证**：新增缓存失效回归；重建后的 `9/9` 性能缓存有效。冷路径约 `1.87s → 0.93s`，热路径约 `0.009s`；research 全量测试和 `git diff --check` 通过。
- **边界**：这是进程内只读缓存，不改变数据、净值或实验状态；源码变化会按既有指纹规则拒绝旧缓存并要求重建，不能把缓存命中当作结果正确性的替代。
## 2026-12-31 增量复盘：健康审计与性能缓存索引
- **事实**：健康审计的互不依赖组件此前部分串行；`cache_status()` 冷启动还要解析 `9` 个约 `7–8MB` 的性能 JSON，只为判断缓存是否有效。
- **修复**：健康审计统一并行执行只读检查；性能构建在原子替换 `9` 个账户文件后写入 `status.json`，索引同时绑定源码哈希、账户文件 inode、修改时间和大小。索引失效时自动回退到原有完整 `read()` 校验。
- **验证**：`performance.cache_status()` 冷调用约 `1.2s → 0.23s`；健康审计在连续五次冷进程中约 `1.03–1.07s`，均返回 `ready`；新增缓存索引失效回归测试，未改变 `read()` 的 checksum、来源哈希、本金/情景校验。
- **决定**：这是只读审计路径优化，不改变策略、数据、净值或 Gate；不允许把 `status.json` 单独视为净值正确性证明，完整 `read()` 仍是策略结果合同的最终校验。
## 2026-12-31 增量复盘：Dashboard 大响应压缩
- **事实**：策略结果合同包含逐日净值曲线，单个 `10000/base` JSON 约 `3.73MB`；本地 Dashboard 未协商压缩时响应传输和序列化占用明显高于其他接口。
- **修复**：`research.studio.Handler` 对明确声明 `Accept-Encoding: gzip` 且超过 `8KB` 的 JSON 响应使用 deterministic gzip level 1；未声明压缩、HTML/CSV 和小响应保持原样，并设置 `Content-Encoding` 与 `Vary`。
- **验证**：真实 HTTP 请求的策略结果响应约 `3.73MB → 1.10MB`，耗时约 `212ms → 126ms`；解压后仍为 `strategy-results-v1`、`53` 条记录，新增协商边界回归测试。
- **决定**：只优化 Dashboard 传输，不改变结果合同、净值、数据时点或研究准入；压缩失败不会被当作策略或数据失败。
## 2026-12-31 增量复盘：性能缓存重复重放保护
- **事实**：profiling 显示 `python3 -m research.performance` 的全量重放约 `42–43s`；主要耗时来自 CN68/CN61 因子计划构建和账户模拟，而不是 Dashboard HTTP。此前每次重复执行命令都会重新计算同一份已冻结结果。
- **修复**：`research.performance` 现在先核对源码哈希、输入哈希和 `status.json` 文件元数据；缓存有效时直接跳过全量重放。需要主动重算时必须显式使用 `python3 -m research.performance --rebuild`。
- **验证**：定向性能测试、语法检查和健康检查通过；缓存刷新后的重复命令从约 `42s` 降到约 `0.29s`，健康状态仍为 `ready`、`9/9` 文件有效。
- **边界**：这是避免重复计算的执行保护，不把轻量索引当作结果正确性的替代；输入或源码指纹变化会自动进入重建路径，历史数据、策略规则和 Route Gate 不变。
## 2026-12-31 增量复盘：实验工厂历史边界
- **事实**：`research.experiment_runner summary` 当前有 `8` 个历史 run receipt，均可验证；CN75/CN76/CN83 等候选历史登记仍使用 `source_commit=working-tree` 且没有 runner 声明，因此不能由工厂复跑或晋级。CN82 已单独完成固定源码和收据封存。
- **决定**：不追溯改写历史记录，也不把已有性能缓存当成工厂 receipt。以后新增候选必须在干净工作树、固定 commit、固定 runner、固定输入和 Gate 通过后执行；结果必须由 `run_manifest.json` 验证后才进入工作台。
- **边界**：这些旧候选继续作为诊断和历史证据展示，但 provenance gate 保持 blocked；这不是策略失败，也不是允许绕过时点与执行证据的理由。

## 2026-12-31 增量复盘：FTShare 点时证据补查
- **事实**：本机 catalog 的 `fundamental_events` 有 `432,880` 条记录，显式 `available_at` 从 `2026-10-12` 到 `2026-12-31`；但固定 10 对旧/新代码样本没有对应财务事件行，样本 `available_at_rows=0`。
- **修复**：`route_b_ftshare_coverage.py` 现在单独统计可选的 `fundamental_events` 证据，并把全表覆盖与固定样本覆盖分开；没有把它写入身份映射或收益输入。
- **决定**：这条数据源只改善证据审计，不解除 Route B；仍缺经济证券连续性、历史公告可见性和个人持有人权益闭环，不重复启动股票因子/Barra/优化器回测。

## 2026-12-31 增量复盘：健康合同接入 FTShare 证据
- **事实**：`research/health.py` 现在聚合 `route_b_ftshare_coverage/summary.json`，统一暴露全表行数、显式 `available_at` 行数、固定样本覆盖、映射准入和 Route B 决策；当前固定样本 `available_at_rows=0`、`mapping_allowed=false`、`route_b_admission=false`。
- **验证**：定向测试 `6` 项、research 全量测试通过，`git diff --check` 通过；健康聚合只读，不会把诊断证据误变成策略输入。
- **决定**：系统健康 `ready` 与 Route B 策略准入继续分离；在身份连续性、历史可见时间和公司行为/持有人权益闭环补齐前，禁止运行股票收益、Barra、MVO、HRP、HERC、Swan Beta 或 ML 正式回测。

## 2026-12-31 增量复盘：免费源审计基线确认
- **事实**：现有 `research/route_b_source_audit.py` 已提供本地 FTShare catalog 的只读 schema/覆盖审计，无需重复开发同类入口。当前 `market_events` 从 `2021-02-25` 开始，`fundamental_events` 的显式可用时间仅覆盖 `2026-10-12` 至 `2026-12-31`，`security_status_events` 只有 `2026-07-14`，均不足以覆盖 Route B 要求的 `2017-12-29` 起点。
- **验证**：审计报告版本 `route-b-ftshare-source-audit-v1`，状态 `audited`，只读，未访问交易接口、未生成收益、未改变 Gate；当前结论仍是 `blocked`。
- **决定**：下一步只做外部身份参考源的 schema/日期语义/固定样本审计，不下载大型全量库，不把当前快照、`received_at` 或 `source_published_at` 解释成历史 `available_at`。

## 2026-12-31 增量复盘：健康审计热路径优化
- **事实**：完整 `health.audit()` 剖析显示 ETF catalog SQLite 扫描约 `5.7s`，免费源 BaoStock 缓存盘点约 `1.2s`；重复请求会重新做相同的只读工作。
- **修复**：`ftshare_etf_coverage.audit()` 和 `free_source_audit.audit()` 现在按输入文件 inode/修改时间/大小、参数和目录文件清单缓存已完成报告；任何源文件变化都会失效，返回值使用深拷贝，调用方不能污染缓存。
- **验证**：新增两个缓存复用/失效测试；完整健康路径冷启动约 `7.43s`，同一进程热路径约 `0.021s`，约 `357x`；冷启动仍执行完整审计，不使用未验证的持久化摘要。
- **边界**：缓存只优化重复的只读审计，不改变数据、研究准入或策略结果；若要降低首次启动耗时，必须另做带数据库签名的持久化摘要并单独审计，当前不提前引入。

## 2026-12-31 增量复盘：Route A 前瞻边界核对
- **事实**：CN14/CN83 均为 `0/12` 个真实月末 receipt，`future_returns_recorded=false`；冻结研究快照仍为 `20261215`，健康检查标记为滞后 `16` 天。当前 live probe 没有 endpoint 缺口，但 catalog 以 `20261230` 为核验日时，`510880.SH` 和 `511010.SH` 存在历史覆盖缺口。
- **决定**：不能把 live endpoint 健康、catalog 最新观察日或纸面目标当作历史前瞻样本；本轮没有重试 FTShare、没有 seal、没有写入未来收益。下一次只在合法封存窗口确认后运行一次只读 preflight，ready 后再人工 seal。

## 2026-12-31 增量复盘：CN83 preflight 限流边界
- **事实**：在上海时间 `2026-12-31 19:39` 的合法窗口执行了一次 CN83 只读 preflight；FTShare 返回 HTTP `403 temporarily_banned`，结构化 `retry_after_seconds=69065`，提示等待 `19 小时 11 分钟 5 秒`。
- **决定**：不再持续重试；按返回值最早不早于 `2027-01-01 14:50:37 Asia/Shanghai` 再做一次 preflight。此次没有 seal、没有写入 receipt、没有生成未来收益或订单。

## 2026-12-31 增量复盘：FTShare 冷却保护与重复错误防护
- **事实**：单次 HTTP 限流已经给出明确的 `retry_after_seconds`；如果每次 Dashboard 刷新或 CLI 重试都重新请求，会放大限流并污染前瞻边界。
- **修复**：新增 `research/ftshare_guard.py`，在 `~/Library/Caches/black-swan-research/ftshare_cooldown.json` 保存本机冷却状态；CN14/CN83 production preflight 和 Dashboard API（`/api/forward-preflight`、`/api/forward-cn83-preflight`）在冷却期直接返回 `blocked`，不再发起 FTShare 请求。注入测试日历仍绕过网络保护，保持确定性测试。
- **边界**：冷却文件是只读保护缓存，不是研究数据、receipt 或策略输入；损坏/过期缓存会失效，不阻止正常检查；缓存不可写时保留原始 FTShare 结果并显式记录保护失败，不能把保护层故障伪装成成功。
- **验证**：新增冷却记录、过期恢复、跨协议来源、不可写缓存回归；定向测试、research 全量单元测试、`git diff --check` 和组织审计均通过。该机制不解除 Route A/B 任何 Gate，也不生成未来收益。

## 2026-12-31 增量复盘：健康审计并行化
- **事实**：健康冷启动剖析中，`performance_cache`、`free_sources` 和 `route_a_etf_coverage` 三个审计合计占主要耗时，彼此只读且没有数据依赖。
- **修复**：`research/health.py` 仅并行这三个独立审计；控制面、Route A/B Gate、前瞻状态和报告组装仍保持原顺序与原语义。
- **验证**：`health_test`、`studio_test` 和全量 research 测试通过；冷路径从约 `7.6s` 降至 `5.8s`，热路径保持约 `0.02s`，Route B 仍为 `allowed=false`。
- **边界**：没有并行任何会生成信号、写入 receipt、访问 FTShare 或改变 Gate 的操作；后续若要继续降低冷启动，必须先重新剖析，不能用无签名持久化摘要替代完整证据审计。

## 2026-12-31 增量复盘：Dashboard 旧进程检测
- **事实**：代码更新后，8876 端口仍可能由旧版本 Dashboard 占用；直接访问新 API 会得到旧代码的 404，不能据此判断新代码没有接线。
- **修复**：`/api/health` 现在附带 `control_plane` 新鲜度；`research.cycle` 缺少该字段或发现 `stale=true` 时 fail-closed，并明确要求重启工作台，不把旧进程报告当作当前结果。
- **验证**：新增 stale/缺字段/当前控制面响应测试；在独立临时端口实测 CN14/CN83 preflight 路由均返回正确协议。现有 8876 进程未被强制中断。
- **边界**：这是运行时版本一致性保护，不改变研究结果、数据 Gate、FTShare 请求策略或未来收益记录。

## 2026-12-31 增量复盘：隔离端口启动与真实 HTTP 验证
- **事实**：固定端口会让旧进程遮蔽新代码，单靠字符串测试不能证明工作台实际可用。
- **修复**：`research.studio` 支持 `--host 127.0.0.1|localhost` 和 `--port`；默认行为仍是 `8876`，隔离实例可使用其他回环端口，不接收公网请求。
- **验证**：在 `8877` 启动当前代码并通过真实 HTTP 访问 `/api/health`、`/api/forward-preflight` 和 `/api/forward-cn83-preflight`；返回 `ready/stale=false`，两个 preflight 均按冷却保护返回 `blocked`。现有 `8876` 进程未被中断。
- **边界**：端口参数只改变本机监听位置，不改变数据、策略规则、Gate 或 FTShare 访问策略。

## 2026-12-31 增量复盘：冷启动回放热点优化
- **事实**：第二次 profiling 确认剩余主要成本是 CN68 账户模拟、`execution.simulate` 和结果 JSON 落盘；没有证据表明 Dashboard HTTP 是当前瓶颈。
- **修复**：`stock_panel.eligible()` 改为直接按日期切片并捕获缺失日期，避免每个月重建完整日期索引；`cn61.future_perturbation_check()` 复用同一轮已经构建的原始计划，仍对未来扰动后的计划做独立重算和逐目标比较；性能缓存调用 `lab.experiment(..., account_log_only=True)` 时保留归因一致性校验，只跳过不被使用的归因明细、现金桥、曲线和订单汇总物化。
- **验证**：相关 `7` 项测试通过；强制重建仍生成 `9` 组账户、每组 `56` 条净值，冷启动从约 `42s` 降到约 `24–26s`；默认缓存命中约 `0.22–0.29s`。全量测试和健康检查继续通过。
- **边界**：只减少重复计划构建、日期索引和未使用的诊断输出，没有改变候选池、信号日、执行日、未来扰动审计或任何收益计算；账户模拟、逐日日志、归档指标校验和 JSON 落盘仍保留，避免用不透明并行化掩盖回测语义。

## 2026-12-31 增量复盘：Dashboard 状态快照缓存
- **事实**：真实 HTTP profiling 显示 `/api/state` 首次请求约 `2.6s`，主要成本是重复构造 `route_a_status`、覆盖率和 `55 万字节`状态 JSON；策略结果接口约 `0.1s`，不是当前首页瓶颈。
- **修复**：工作台启动时一次构造只读状态快照和性能覆盖率；`/api/state` 按控制面 fingerprint 缓存已序列化 JSON，控制面变化时自动失效并显示 `stale=true`，不缓存动态健康接口和前瞻 preflight。
- **验证**：真实隔离端口 HTTP 的 `/api/state` 从约 `2.6s` 降至约 `0.01s`，重复请求稳定；状态大小和字段合同不变，健康仍为 `ready`，Route B 仍 `allowed=false`。
- **边界**：缓存只针对服务器启动时已经加载的工作台状态；控制面修改不会被静默采用，必须重启工作台；没有缓存信号、未来收益、FTShare 请求或券商操作。

## 2026-12-31 增量复盘：Route A 接入实验工厂
- **历史事实**：接入前，`experiment_runner` 已能验证历史 receipt，但 Route A 的主候选 `CN82` 使用 `source_commit=working-tree`，不能由统一入口复跑；这让“有实验登记”和“可复现执行”之间留下断点。
- **修复**：为 `CN82` 登记固定模块、输出目录、四个冻结输入文件和已通过的 data/temporal/execution/capital Gate；runner 不要求未通过的 robustness Gate，因此可以生成审计 receipt，但不会晋级。
- **边界**：没有改变 CN82 的 60 日窗口、12% 目标、ETF 池、执行规则或结果状态；CN83 因依赖已否决的 CN80，仍不强行接入，避免伪造依赖闭环。

## 2026-12-31 增量复盘：CN82 收据封存
- **事实**：CN82 已完成一次真实的只读工厂运行，生成 `research/runs/CN82/CN82-ae3144f0be637cd6/`；manifest、输入哈希、输出哈希、源码版本和空错误日志均可验证，实验状态仍为 `candidate`。
- **决定**：把该收据纳入版本控制，作为可复现审计证据；`future_returns_recorded=false`，`promoted=false`，robustness Gate 仍为 `false`，因此不把它解释成前瞻收益或正式策略。
- **性能与防错边界**：不因收据落盘而缓存动态健康、FTShare 请求、前瞻 preflight 或订单接口；不重复搜索 CN82 的窗口、目标波动率或 ETF 参数。后续只维护固定规则并等待合法前瞻样本。

## 2026-12-31 增量复盘：FTShare available_at 语义拆分
- **事实**：本地 `fundamental_events` 全表有 `432,880` 条记录带记录级 `available_at`，但 payload 仅有 `61,808` 条声明 `availability=available`，另有 `371,072` 条声明 `availability=unavailable`；固定身份样本的可用事实仍为 `0`。
- **修复**：`route_b_ftshare_coverage` 现在同时输出 `available_at_rows`、`available_value_rows` 和 `unavailable_value_rows`，不再把批次记录时间当成可用财务事实；旧字段保持兼容，Route B admission 逻辑不放宽。
- **决定**：这只是证据审计精度提升，不解除 `available_at`、经济证券连续性或持有人权益 Gate；不启动股票收益、Barra、Swan Beta 或 ML 回测。

## 2026-12-31 增量复盘：策略结果合同热缓存
- **事实**：profiling 显示 `/api/strategy-results` 的主要成本是每次重新构造 `53` 条策略记录和 benchmark 对齐合同，而不是网络传输；冷调用约 `113ms`，重复调用约 `0.24–0.33ms`。
- **修复**：`performance.result_contract()` 增加进程内只读缓存，绑定性能文件 inode/修改时间/大小、性能源指纹和 `experiments.json` 哈希；性能重建或控制面变化会失效，不缓存动态健康、前瞻或订单。
- **验证**：结果合同对齐测试、全量 `402` 项测试、health、organization 和 `git diff --check` 通过；净值计算、benchmark 绑定、未来数据规则和策略准入不变。

## 2026-12-31 增量复盘：Dashboard 性能响应统一缓存
- **事实**：`/api/performance/<capital>/<scenario>` 仍会在每次请求中重新序列化多 MB 的只读性能合同；策略结果接口已经缓存，但首页同时加载两个接口时仍有重复 CPU 和 JSON 编码成本。
- **修复**：`research.studio` 增加统一的进程内只读 JSON 响应缓存；performance 响应按已验证的性能对象身份和请求参数缓存，策略结果继续绑定源文件/控制面 fingerprint。对象身份、源文件或控制面变化时自动失效。
- **验证**：真实隔离端口 HTTP 测得 `/api/strategy-results/10000/base` 首次约 `106ms`、热请求均值约 `1.88ms`；`/api/performance/10000/base` 首次约 `212ms`、热请求均值约 `3.00ms`。定向测试、全量 research 测试、语法检查和 `research.cycle` 均通过。
- **边界**：只缓存确定的只读展示结果，不缓存 health、FTShare 请求、前瞻 preflight、订单或动态持仓；工作台仍需在代码/控制面变化后重启，不能用旧进程冒充新版本。

## 2026-12-31 增量复盘：端点级性能停止条件
- **事实**：在重启后的 `8877` 实例上，`/api/health` 首次约 `13ms`、热请求约 `0.9ms`，`/api/state` 约 `4.6/0.9ms`，`/api/organization` 约 `0.4/0.3ms`；策略结果和性能合同热请求约 `2ms`。
- **决定**：当前主要 HTTP 路径已不再显示可观的重复计算瓶颈；不继续增加缓存层或并行化。下一次性能改动必须先有新的 profiling 证据，否则视为低性价比和潜在审计风险。

## 2026-12-31 增量复盘：研究工厂批量准入预检
- **事实**：runner 已能安全执行单个已登记实验，但逐个试运行会把“缺 Gate、源码未固定、依赖阻塞、输入缺失”和“已有 receipt”混在一起，容易造成重复尝试。
- **修复**：新增 `python3 -m research.experiment_runner plan`，只读检查全部登记实验并计算幂等 `run_id`；输出 `run`、`reuse` 或 `blocked`。失效/残缺 receipt 不会被当成可复用结果。
- **验证**：runner 定向测试通过；当前工作树有未提交改动时，真实 plan 对全部 `87` 个实验 fail-closed 为 `blocked`，没有创建 runs 目录、执行模块或写入 receipt。
- **边界**：这只是工厂的准入层，不是自动参数搜索、策略晋级或收益证据；候选生成、固定评价合同和淘汰规则仍需先登记后才能开发。

## 2026-12-31 增量复盘：准入预检接入工作台
- **修复**：工作台状态新增 `experiment_plan`，提供 `/api/experiment-plan` 和首页准入卡片；它与 CLI `plan` 使用同一份启动时快照。
- **验证**：Python、runner/studio 定向测试、全量 research 测试和浏览器脚本语法解析通过；没有执行实验或写入 receipt。
- **边界**：控制面变化必须重启后才会刷新预检；该卡片只显示准入状态，不把 `run/reuse` 解释成收益、前瞻或上线资格。

## 2026-12-31 增量复盘：runner release pin 复核
- **事实**：升级 `experiment_runner` 后，CN82/CN117/CN118/CN120 的历史源码 pin 都早于当前 runner 版本，`plan` 正确地把它们阻塞；旧 receipt 仍然有效，但不能被新 runner 静默复用。
- **修复**：将仍在使用的四个实验显式 pin 到当前 release `9081f820...`；CN119 已退役，不重新开放。历史 receipt 不改写，新运行会产生新的幂等 run_id。
- **边界**：这是执行器版本发布，不是策略规则、数据快照或收益结果变更；重跑仍需通过各自 Gate，且不会自动晋级。

## 2026-12-31 增量复盘：runner 控制面白名单回归
- **发现**：`_source_matches` 的控制面白名单漏掉了 `PROGRAM.md` 和大写 `ROADMAP.md`；文档更新会错误地阻止仍然有效的 runner 源码 pin。
- **修复**：补齐白名单并增加“文档变更允许、代码变更拒绝”的回归测试；随后将四个 active runner 实验 pin 到 release `94a73f4...`。
- **边界**：只放行明确的控制面文档后代，不放行策略/执行器代码变化；历史 receipt 不改写。

## 2026-12-31 增量复盘：CN117 当前 release receipt
- **事实**：CN117 在 release `8142d4d2...` 成功重跑并生成新的可验证 receipt；三档资金均无未成交，执行后现金约 `57.37% / 44.83% / 34.35%`，CN83 在该信号日没有目标而保持全现金。
- **决定**：将新 receipt 作为 CN117 canonical，旧 receipt 继续保留为历史版本；该结果只用于执行容量审计，不生成未来收益、alpha 或上线结论。

## 2026-12-31 增量复盘：runner 幂等指纹修复
- **发现**：虽然控制面文档后代允许复用源码 pin，`run_id` 仍使用当前 HEAD；每次文档提交都会制造新的候选 run，违背幂等预期。
- **修复**：run fingerprint 现在绑定实验声明中的显式 `source_commit` pin、冻结输入和 runner 参数；增加跨控制面后代的稳定性测试，并将 active runner 实验 pin 到 release `7bda9f4...`。
- **边界**：代码/执行器版本变化仍必须重新 pin 和重新验证；只改控制面文档不会重复执行。历史旧格式 receipt 保留，不被覆盖。

## 2026-12-31 增量复盘：CN117 幂等修复后的 canonical receipt
- **事实**：CN117 在 runner release `72847d066a4f4dde15c7ad11eae0cbe2430ec84f` 生成并通过 `experiment_runner verify` 的新 receipt：`research/runs/CN117/CN117-ac3361211b7aa054/run_manifest.json`，manifest SHA-256 为 `81ffee1d37d913359e4ee169896ffbbde7f4a6ab55303c06198ab53e7f685f15`。
- **决定**：将该 receipt 设为 CN117 canonical；旧 receipt 不删除、不覆盖。三档资金仍无未成交，执行后现金约 `57.37% / 44.83% / 34.35%`，CN83 在该信号日保持全现金。
- **边界**：这是整手执行与现金审计，不是股票收益、alpha、前瞻样本或上线资格；`future_returns_recorded=false`、`promoted=false` 保持不变。

## 2026-12-31 增量复盘：结果文档不应阻塞 runner
- **发现**：CN117 canonical 结果文档更新后，runner 将 `research/CN117.md` 误当作代码变化，导致 `plan` 错误地把合法实验阻塞，不能复用已验证 receipt。
- **修复**：将 `research/CN*.md` 纳入明确的文档控制面；增加回归测试，文档后代允许复用源码 pin，Python/执行器变化仍然拒绝。
- **边界**：此修复只影响准入判断和幂等复用，不改变任何数据、信号、执行结果、收益或 Route B Gate。

## 2026-12-31 增量复盘：CN117 runner 白名单 release receipt
- **事实**：由于上项白名单修复改变了 runner 代码，旧 receipt 按规则不能静默复用；四个 active runner 已 pin 到 release `308b59d331823cfdd44288761b668fdcdf0e7bb1`，CN117 已重新执行并通过 verify。
- **决定**：新 canonical receipt 为 `research/runs/CN117/CN117-5d55b89743de8705/run_manifest.json`，manifest SHA-256 为 `5869b16e26a60fdd4e99328f6dff140e52ed817916282f735acb0e3035123e7b`；旧 receipts 全部保留。
- **边界**：输出与前一 receipt 的订单、报告和哈希一致；仍是 execution-only，`future_returns_recorded=false`、`promoted=false`，没有收益或上线结论。

## 2026-12-31 增量复盘：CN82 execution receipt
- **事实**：CN82 在当前 runner release `aea745dc583358458a8b877f21a7cd9c51a76fe0` 下完成并通过 verify；receipt 为 `research/runs/CN82/CN82-05cc5c466ee17b4f/run_manifest.json`，manifest SHA-256 为 `4d0a5c72f8c3b7523373f2312c454be1fab494f22b6fd866aced65a0066c2037`。
- **边界**：这是预注册的 ETF 执行审计，不是新收益回测；CN82 原有候选结论不变，`future_returns_recorded=false`、`promoted=false`。

## 2026-12-31 增量复盘：CN118 execution matrix receipt
- **事实**：CN118 已在 CN117 之后按固定矩阵完成：`107` 个信号、`5,778` 个账户情景、`23,166` 条订单行；receipt 为 `research/runs/CN118/CN118-a610cd153ad3c4ce/run_manifest.json`，manifest SHA-256 为 `a50de2e1903f7e58b86ad3c44d495c712d6566e74ff53b6e5c285d757b11aeb1`。
- **诊断**：订单行中 `19,842` 条 filled、`1,413` 条 below-lot、`1,278` 条 guard、`579` 条 partial、`54` 条 limit；这说明资金规模与整手/执行保护仍是主要约束。
- **边界**：CN118 仍是执行可行性诊断，不生成未来收益、benchmark、alpha 或上线许可。

## 2026-12-31 增量复盘：CN120 retry execution receipt
- **事实**：CN120 已在 CN118 之后按固定 `0/1/2/3` retry horizon 完成，`107` 个信号、`23,112` 个情景行和 `134,079` 条订单行；canonical receipt 为 `research/runs/CN120/CN120-68a1b92fb34e9783/run_manifest.json`，manifest SHA-256 为 `634004847e61665efc019df1bfe00fdbd8aed8558498a7e20d826998f4f0b0f2`。
- **诊断**：retry-3 相比 retry-0 的平均 final gap 从 `37.78` 降至 `15.18` lots，平均 fill rate 从 `94.70%` 升至 `96.26%`，平均 fees 从 `215.91` 升至 `240.92`；效果是执行成本换完成度。
- **边界**：CN120 仍是 execution-only 组件审计，不产生收益、alpha 或上线结论。

## 2026-12-31 增量复盘：工作台性能基线
- **实测**：隔离 Dashboard `8877` 在当前快照下 `/api/state` 约 `0.9ms`、`/api/organization` 约 `0.4ms`、`/api/experiment-plan` 约 `0.5ms`、`/api/roadmap` 约 `1.2ms`、`/api/health` 约 `12.1ms`；state payload 约 `583KB`，roadmap payload 约 `160KB`。
- **结论**：启动快照、性能缓存和控制面 fingerprint 已把动态请求从研究计算中隔离；当前没有足够证据继续改运行时路径。
- **边界**：`research/runs` 约 `232MB`，主要是不可删除的历史 execution receipt；不为追求体积而压缩、覆盖或删除证据。后续若要优化存储，必须另立兼容格式和完整性迁移方案。

## 2026-12-31 增量复盘：receipt 展示分层
- **发现**：Dashboard 原先把同一实验的所有历史 receipt 直接平铺，容易把旧版本误看成当前结果；这不影响审计完整性，但降低了工作台可读性。
- **修复**：`/api/research-runs` 为每个实验标记 `latest_verified`，同时返回 `latest_runs` 和 `historical_count`；首页默认展示每个实验的最新 verified receipt，历史版本放入可展开区域。
- **边界**：没有删除、覆盖或重新解释任何 receipt；该改动只改善索引和展示，不改变收益、Gate 或实验准入。

## 2026-12-31 增量复盘：工作台状态同步
- **发现**：`WORKBENCH.md` 仍只描述 CN117/CN118 的 execution receipt，未反映 CN82/CN120 已完成，导航层和 runner 实际状态出现滞后。
- **修复**：更新工作台总览，明确四个 active runner 实验均已有可验证 receipt，并把 M1 下一步写成“固定前瞻与候选淘汰闭环”。
- **边界**：这是控制面文档同步，不改变实验状态、收益结论、Route A/B Gate 或历史文件。

## 2026-12-31 增量复盘：runner 源码 pin 的无关 UI 误阻塞
- **发现**：Dashboard 的 `studio.py`、`studio.html` 或其测试改动会让全仓库 HEAD 变化，runner 因此阻塞所有 active 实验，即使声明的执行模块、数据和输出完全未变。
- **修复**：增加明确的 `RUNNER_IRRELEVANT_PATHS`，只把 Dashboard 展示层排除在 runner 源码比较之外；实验模块、执行器、数据合同和输入文件仍然 fail-closed。
- **边界**：这不是放宽策略代码准入；它只避免无关展示改动重复生成相同 execution receipt，后续仍需 pin 新 runner release 并验证。

## 2026-12-31 增量复盘：CN82 新 runner receipt
- **事实**：runner 代码修复后，CN82 按新 pin `0188582348976f436fbd3bc4eaa598d96765778f` 重新执行并通过 verify；新 receipt 为 `research/runs/CN82/CN82-52fe22a01c3fae5a/run_manifest.json`，manifest SHA-256 为 `4fd23fee3cdd73f5e2002026a2058524645ad7bf86b4a1fb980825ce30c4e6ee`。
- **边界**：订单和报告用于同一冻结 ETF 执行审计，旧 receipt 不删除；仍不生成收益、alpha 或上线结论。

## 2026-12-31 增量复盘：CN117 新 runner receipt
- **事实**：CN117 按 runner pin `0188582348976f436fbd3bc4eaa598d96765778f` 重新执行并通过 verify；新 receipt 为 `research/runs/CN117/CN117-f8561c9a3ba701e3/run_manifest.json`，manifest SHA-256 为 `727cdc25b665b7996557c49520bd627d9df74eee14b3e7d53e699eeee112a326`。
- **边界**：三档资金执行输出与既有冻结快照一致；旧 receipt 保留，仍是 execution-only，不生成未来收益或上线结论。

## 2026-12-31 增量复盘：CN118 当前 runner receipt
- **事实**：CN118 的最新 receipt `research/runs/CN118/CN118-98ef6a81514ddc32/run_manifest.json` 通过 verify，manifest SHA-256 为 `3830492ace0705f56621821023c3147759130955103cdd8b56fea295cd9e91c4`。
- **校验**：新 receipt 与既有 CN118 结果保持 `107` 个信号、`5,778` 个情景、`23,166` 条订单及相同状态分布；旧 receipt 保留为历史证据。
- **边界**：这是 runner release/canonical 指针修正，不是新策略、收益或前瞻数据；`future_returns_recorded=false`、`promoted=false` 不变。

## 2026-12-31 增量复盘：CN120 当前 runner receipt
- **事实**：CN120 按当前 release 重新运行并通过 verify；canonical receipt 为 `research/runs/CN120/CN120-3f141d7e7cb3b39b/run_manifest.json`，manifest SHA-256 为 `f88618d738012b8c276c98cff096b94b3475e1fb96cbb13bd864a9363eb4e277`。
- **校验**：新 receipt 的报告 `23,112` 行、订单 `134,079` 行，和前一 canonical receipt 的 artifact SHA-256 完全一致；旧 receipts 保留。
- **边界**：这是 runner release/canonical 指针更新，不改变 CN120 的 retry 结论，也不生成收益、前瞻或上线证据。

## 如何查路线

- 看当前分支：本页方向地图。
- 看全部路线节点：`routes.json` 或 `GET /api/roadmap` 的 `route_nodes`。
- 看实验合同和停止条件：`experiments.json` 或 `GET /api/roadmap` 的 `experiments`。
- 看完整证据：对应的 `research/CNxx-plan.md` 和 `research/CNxx.md`。
- 看历史长日志：[`ROADMAP_AB.md`](ROADMAP_AB.md)。它保留时间线，不与本页合并。
