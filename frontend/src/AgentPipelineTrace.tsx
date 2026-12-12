import { ChartCandlestick, Check, ClipboardCheck, Newspaper, ShieldCheck } from "lucide-react";
import type { Item } from "./api";
import "./pipeline.css";

const roles = {
  intelligence: [Newspaper, "情报分析师", "新闻与公告", "分析中"],
  technical: [ChartCandlestick, "技术与因子分析师", "量价与趋势", "分析中"],
  strategy: [ClipboardCheck, "证据评分", "按证据独立计算", "评分中"],
  risk: [ShieldCheck, "仓位校验", "估算可新增仓位", "校验中"],
} as const;
type Role = keyof typeof roles;
const modes: Record<string, string> = {
  model: "模型分析", partial: "模型与规则分析", facts: "规则分析（未使用模型）",
};
const verdicts: Record<string, string> = {
  PASSED: "通过", CLAMPED: "可新增仓位受限", REJECTED: "不可新增仓位",
};

function FlowLine({ state, branch }: { state: string; branch?: "upper" | "lower" }) {
  const horizontal = branch ? "M0 25 C42 25 32 50 76 50 H100" : "M0 50 H100";
  const vertical = branch ? "M25 0 C25 50 50 36 50 80 V100" : "M50 0 V100";
  return <svg className={`pipeline-line ${branch || ""} ${state}`} viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
    <path className="across track" d={horizontal} />
    <path className="down track" d={vertical} />
    <path className="across" d={horizontal} pathLength="100" />
    <path className="down" d={vertical} pathLength="100" />
  </svg>;
}

export function AgentPipelineTrace({ nodes, mode, interrupted = false, phase }: {
  nodes: Item; mode?: string; interrupted?: boolean; phase: string;
}) {
  function state(id: Role) {
    const status = nodes[id]?.status;
    return interrupted && status === "running" ? "interrupted" : status || "ready";
  }
  function card(id: Role) {
    const [Icon, title, hint, active] = roles[id];
    const node = nodes[id];
    const status = state(id);
    const done = status === "completed";
    let detail: string = hint;
    if (status === "interrupted") detail = "已中断";
    if (status === "running") detail = active;
    if (done) {
      if (id === "strategy") detail = `${node.confidence ?? "—"} / 100 分`;
      else if (id === "risk") detail = verdicts[node.verdict] || "已校验";
      else detail = node.evidence_count != null ? `引用 ${node.evidence_count} 条` : "已完成";
    }
    return <div className={`pipeline-node ${status}`}>
      <span className="pipeline-icon"><Icon aria-hidden="true" size={19} /></span>
      <div>
        <strong>{title}</strong>
        <span className={`pipeline-state ${node?.verdict || ""}`}>
          {done && !node.verdict && <Check size={14} aria-hidden="true" />}
          {detail}
        </span>
      </div>
    </div>;
  }

  const { strategy, risk } = nodes;
  const progress = interrupted ? "研判中断" : mode ? `研判完成 · ${modes[mode] || mode}`
    : risk ? "校验仓位" : strategy ? "独立评分"
    : nodes.intelligence || nodes.technical ? "并行分析" : phase;
  return <>
    <div className="pipeline-heading">
      <h2>多智能体研判</h2>
      <span role="status">{progress}</span>
    </div>
    <div className="agent-pipeline" role="group" aria-label="多智能体协作流程">
      <div className="pipeline-pair">
        {card("intelligence")}
        {card("technical")}
      </div>
      <div className="pipeline-connector">
        <FlowLine branch="upper" state={state("intelligence")} />
        <FlowLine branch="lower" state={state("technical")} />
      </div>
      {card("strategy")}
      <div className="pipeline-connector">
        <FlowLine state={state("strategy")} />
      </div>
      {card("risk")}
    </div>
  </>;
}

export function AgentPipelineDetails({ nodes }: { nodes: Item }) {
  const { strategy, risk } = nodes;
  if (strategy?.status !== "completed" && !risk?.verdict) return null;
  return (
      <details className="pipeline-details">
        <summary>查看评分依据与仓位校验详情</summary>
        {Object.entries(roles).map(([id, [, title]]) => {
          const node = nodes[id];
          return node && <div className="pipeline-meta" key={id}>
            <b>{title}</b>
            {node.mode && <span>{node.mode === "model" ? "模型分析" : "规则分析"}</span>}
            {node.elapsed_seconds != null && <span>{Number(node.elapsed_seconds).toFixed(2)} 秒</span>}
            {node.evidence_count != null && <span>引用 {node.evidence_count} 条</span>}
          </div>;
        })}
        <p>证据得分由公式独立计算，不代表盈利概率。历史相似样本 {strategy?.sample_count ?? "—"} 个。</p>
        <p>{strategy?.formula || "暂无可计算的评分依据"}</p>
        {risk?.verdict && <>
          <b>{verdicts[risk.verdict]} · {risk.verdict}</b>
          {risk.reasons?.map((reason: string) => <p key={reason}>{reason}</p>)}
          <p>仅估算新增仓位容量，不代表买入建议或最大损失保证。</p>
          <b>空头证伪红线</b>
          {risk.redlines?.length ? risk.redlines.map((line: Item) => <p key={line.field}>{line.label}：{line.operator} {line.value}</p>) : <p>缺少有效参考位，暂无可核验红线。</p>}
        </>}
      </details>
  );
}
