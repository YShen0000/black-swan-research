# Experiment Runner

`research.experiment_runner` 是研究工厂的执行边界。它只运行已经登记、固定源码、固定输入和固定 Gate 的实验；它不会修改 `experiments.json`，不会自动晋级，也不会提交订单。

## 运行契约

在实验记录中增加 `runner` 字段后，必须声明：

```json
{
  "module": "research.some_experiment",
  "args": ["--output", "{run_dir}/result.csv"],
  "outputs": ["{run_dir}/result.csv"],
  "data_files": ["research/cache/20261215/cn01.json"],
  "required_gates": ["data", "temporal", "execution", "capital", "robustness"],
  "timeout_seconds": 1800
}
```

输出必须写入 `{run_dir}`，避免覆盖共享结果。输入文件和源码 commit 会在执行前计算指纹；工作树有未提交修改、依赖被阻塞、Gate 未通过或 development end 在未来时，运行会 fail-closed。

## 命令

```bash
python3 -m research.experiment_runner run <EXPERIMENT_ID>
python3 -m research.experiment_runner verify research/runs/<EXPERIMENT_ID>/<RUN_ID>/run_manifest.json
python3 -m research.experiment_runner summary
python3 -m research.experiment_runner plan
```

`plan` 是只读的批量准入预检：它逐项检查状态、源码、Gate、依赖、冻结输入和输出合同，并计算幂等 `run_id`；已有有效 receipt 标记为 `reuse`，其他可运行项标记为 `run`，被阻塞项保留原因。它不会执行模块、写入 receipt 或自动晋级。

Dashboard 的 `/api/experiment-plan` 和首页“研究工厂准入预检”只展示启动时的同一份快照；若控制面 `stale=true`，先重启工作台，不使用旧快照做执行判断。

同一个实验、源码、声明和输入快照会得到同一个 `run_id`。已有 manifest 只会被验证和复用，不能覆盖。命令失败、产物缺失、hash 不一致或记录未来收益都会写成失败/无效状态。

## 与 Dashboard 的边界

运行记录只用于审计和复盘，不能直接进入净值曲线、CAGR 或最大回撤卡片。只有通过现有结果合同、数据/点时/执行/资金/稳健性 Gate 和 provenance 审核的结果，才可能进入策略展示或晋级流程。

## 当前 Route A 接入

`CN82` 已接入固定 runner。它只重跑冻结的六 ETF 波动预算候选，使用 `20261215` 快照和四个公共执行输入，输出隔离到 `research/runs/CN82/<run_id>/`；由于稳健性 Gate 仍未通过，receipt 只证明可复现执行，不代表候选晋级或真实前瞻收益。
