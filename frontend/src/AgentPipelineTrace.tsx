import type { Item } from "./api";
import "./pipeline.css";

const roles = [
  ["intelligence", "情报分析师"],
  ["technical", "技术与因子分析师"],
  ["strategy", "确定性证据评分"],
  ["risk", "账户仓位容量校验"],
];
const modes: Record<string, string> = {
  model: "模型协同推理",
  partial: "部分模型推理 · 部分规则兜底",
  facts: "离线规则速览（未连大模型）",
};
const verdicts: Record<string, string> = {
  PASSED: "通过 PASSED", CLAMPED: "裁剪 CLAMPED", REJECTED: "拒绝 REJECTED",
};
export function AgentPipelineTrace({ nodes, mode, interrupted = false }: {
  nodes: Item; mode?: string; interrupted?: boolean;
}) {
  function card(id: string, title: string) {
    const node = nodes[id] || {};
    const status = interrupted && node.status === "running" ? "interrupted" : node.status;
    const label = ({ running: id === "intelligence" || id === "technical" ? "分析中" : "计算中", completed: "已完成", interrupted: "已中断" } as Item)[status] || "就绪";
    return <article className={`pipeline-node pipeline-${status || "ready"}`} key={id}>
      <strong>{title}</strong>
      <div className="pipeline-meta"><span>{label}</span>
        {node.elapsed_seconds != null && <span>{Number(node.elapsed_seconds).toFixed(2)} 秒</span>}
        {node.evidence_count != null && <span>引用 {node.evidence_count} 条</span>}
      </div>
      {node.mode && <small>{node.mode === "model" ? "模型生成 · 证据约束" : "确定性规则兜底"}</small>}
      {id === "strategy" && status === "completed" && <>
        <p>综合证据得分（非盈利概率） <b>{node.confidence ?? "—"}/100</b></p>
        <small>历史相似样本 {node.sample_count ?? "—"} 个 · 非盈利概率</small>
        <details><summary>查看评分公式</summary><p>{node.formula || "暂无可计算的评分依据"}</p></details>
      </>}
      {id === "risk" && node.verdict && <>
        <b className={`pipeline-verdict verdict-${node.verdict.toLowerCase()}`}>{verdicts[node.verdict]}</b>
        {(node.reasons || []).map((reason: string) => <p key={reason}>{reason}</p>)}
        <small>仅估算新增仓位容量，不代表买入建议或最大损失保证。</small>
        <details open><summary>空头证伪红线</summary>
          {node.redlines?.length ? node.redlines.map((line: Item) => <p key={line.field}>{line.label}：{line.operator} {line.value}</p>) : <p>缺少有效参考位，暂无可核验红线。</p>}
        </details>
      </>}
    </article>;
  }
  return <section className="agent-pipeline" aria-label="多智能体协作流水线">
    <div className="pipeline-heading"><b>3 阶段 · 4 节点协作</b><span className="pipeline-mode">{mode ? modes[mode] || mode : "运行后识别模型或规则模式"}</span></div>
    <p className="pipeline-caption">分析师解读证据；评分独立计算；账户检查仅估算新增仓位容量。</p>
    <div className="pipeline-stages">
      <div className="pipeline-stage"><h4>① 并行独立提议</h4><div className="pipeline-parallel">{roles.slice(0, 2).map(([id, title]) => card(id, title))}</div></div>
      <span className="pipeline-arrow" aria-hidden="true">→</span>
      <div className="pipeline-stage"><h4>② 独立证据评分</h4>{card(...roles[2] as [string, string])}</div>
      <span className="pipeline-arrow" aria-hidden="true">→</span>
      <div className="pipeline-stage"><h4>③ 账户容量校验</h4>{card(...roles[3] as [string, string])}</div>
    </div>
  </section>;
}
