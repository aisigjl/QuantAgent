# QuantAgent 离线评测

评测框架只对实际记录的 `TraceEvent` 评分，不调用模型，也不会在没有运行
结果时生成指标。

仓库提供评测代码和用例。`evaluation/traces/` 与 `evaluation/reports/` 是本地输出目录，
均已加入 Git 忽略；首次克隆后没有既有运行结果，需要按下列步骤生成。

## 1. 校验评测集

```bash
python -m evaluation.cli --validate-only
```

默认数据集包含 36 个 case，覆盖行情分析、RAG、多轮记忆、非法输入、失败
恢复和安全边界。

## 2. 收集 Trace

每个 case 导出为 `<case-id>.jsonl`，例如：

```text
evaluation/traces/native/market-01.jsonl
```

Trace 只记录执行事实、工具、状态、延迟、Token 和错误类型，不记录隐藏思维链，
也不应写入 API Key、完整行情数组或敏感用户信息。

## 3. 生成报告

```bash
python -m evaluation.cli \
  --dataset evaluation/cases/agent_cases.json \
  --trace-dir evaluation/traces/native \
  --output-dir evaluation/reports/native
```

输出 `report.json` 和 `report.md`。分别对 native/text、single/multi-agent、
normal/failure-injection 目录执行，即可形成实验矩阵。RAG 的 BM25/vector/hybrid
模式应使用同一批查询和人工相关性标签单独对比。

## 结果使用原则

- 没有 Trace 的 case 不计入已评测数量。
- 只有同一数据集、同一模型版本和同一数据快照的结果可以直接比较。
- 报告必须同时保留失败样本，不能只展示成功案例。
- “提升准确率”“降低成本”等结论必须引用报告中的实际对照数据。

## 本地 RAG 模式对比

不需要 LLM 或网络即可运行五条人工页码标签的 sanity benchmark：

```bash
python -m evaluation.rag_eval --output-dir evaluation/reports/rag
```

它会真实对比 BM25、vector 和 hybrid 的 Hit@K/MRR，并记录实际向量后端。这个
小集合只能验证链路和发现明显回归，不能代表完整金融问答准确率。
