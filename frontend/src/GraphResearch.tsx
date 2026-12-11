import { useState } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  MarkerType,
  Position,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { api, type Item } from "./api";
import { StockDecision } from "./StockDecision";
export default function GraphResearch() {
  const [input, I] = useState(new URLSearchParams(location.search).get("event")||""),
    [mode, M] = useState("event_id"),
    [result, R] = useState<Item>(),
    [depth, D] = useState(2),
    [busy, B] = useState(false),
    [err, E] = useState("");
  async function run() {
    E("");
    B(true);
    try {
      R(await api("/finance/knowledge-graph/propagate", { [mode]: input }));
    } catch (e) {
      E((e as Error).message);
    } finally {
      B(false);
    }
  }
  const paths: Item[] =
      result?.paths.filter((p: Item) => p.edges.length <= depth) ?? [],
    levels = new Map<string, number>([["event", -1]]),
    links = new Map<string, Item>(),
    scores = new Map<string, number>();
  for (const p of paths) {
    const s = p.nodes.at(-1);
    levels.set(s, Math.min(levels.get(s) ?? Infinity, p.edges.length));
    if (/^\d{6}$/.test(s)) scores.set(s, (scores.get(s) ?? 0) + p.score);
    for (const e of p.edges) links.set(e.edge_id, e);
    if (!p.edges.length)
      links.set("root" + s, {
        source_entity: "event",
        target_entity: s,
        weight: 1,
        transmission_sign: 1,
      });
  }
  const names: Item = result?.names ?? {},
    counts: Record<number, number> = {};
  const nodes = [...levels].map(([id, level]) => ({
    id,
    position: {
      x: level * 210,
      y: (counts[level] = (counts[level] ?? -1) + 1) * 80,
    },
    sourcePosition: Position.Right,
    targetPosition: Position.Left,
    data: {
      label:
        id === "event"
          ? "公告 / 事件源"
          : (names[id] ?? id) +
            " · " +
            (level === 0 ? "直接命中" : level + " 跳"),
    },
  }));
  const edges = [...links].map(([id, e]) => ({
    id,
    source: e.source_entity,
    target: e.target_entity,
    label:
      e.source_entity === "event"
        ? "命中"
        : (e.transmission_sign > 0 ? "+" : "−") + e.weight,
    markerEnd: { type: MarkerType.ArrowClosed },
  }));
  return (
    <section className="panel">
      <h2>公司事件传导</h2>
      <div className="toolbar">
        <label>
          事件来源
          <select
            value={mode}
            onChange={(e) => {
              M(e.target.value);
              I("");
            }}
          >
            <option value="event_id">快讯 / 公告 ID</option>
            <option value="text">输入事件文本</option>
          </select>
        </label>
        <label>
          事件
          <input value={input} onChange={(e) => I(e.target.value)} />
        </label>
        <label>
          传导深度
          <select value={depth} onChange={(e) => D(+e.target.value)}>
            <option value={1}>1 跳</option>
            <option value={2}>2 跳</option>
          </select>
        </label>
        <button className="primary" disabled={busy || !input} onClick={run}>
          计算传导
        </button>
      </div>
      {err && <p role="alert">{err}</p>}
      {result && (
        <>
          <h3>{result.event.text}</h3>
          <small>
            可用于收盘研究的日期 {result.event.publish_date}　半衰期{" "}
            {result.event.half_life_days} 个交易日
          </small>
          <div style={{ height: 270, marginBlock: 16, background: "#102522" }}>
            <ReactFlow
              key={result.event.event_id + depth}
              nodes={nodes}
              edges={edges}
              fitView
              colorMode="dark"
            >
              <Background />
              <Controls />
            </ReactFlow>
          </div>
          <h3>NewsDrivenFactor 得分</h3>
          {[...scores].map(([s, v]) => (
            <div className="evidence-line" key={s}>
              <b>
                {names[s]} {s}
              </b>
              <span>{v.toPrecision(4)}</span>
              <StockDecision symbol={s} />
            </div>
          ))}
        </>
      )}
    </section>
  );
}
