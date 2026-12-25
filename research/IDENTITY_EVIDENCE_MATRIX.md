# Route B · 身份证据矩阵

`identity_evidence_matrix.py` 把固定 10 对代码变更样本的证据拆成可审计列。它只整理已经存在的 `identity_gate.csv` 和 `identity_sample_audit.csv`，不从价格连续、代码相邻或标题相似推断经济证券连续性。

生成：

```bash
python3 -m research.identity_evidence_matrix
```

每一对样本分别列出：

- 代码变更时间线和旧/新代码最后/首次交易日；
- 交易日间隔和公告索引数量；
- 强标题线索，但明确标记“正文未核验”；
- `published_at`、`available_at`、经济证券连续性；
- 持有人权益、到账/可卖证据；
- 当前隔离/准入决定及阻塞原因。

当前矩阵是证据层产物，不是收益回测输入。只要 `available_at`、经济证券连续性、持有人权益和执行闭环仍未证明，所有样本继续 `isolate`，Route B Global Gate 继续关闭。
