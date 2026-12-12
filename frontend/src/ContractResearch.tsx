import { useEffect, useState } from "react";
import { api, type Item } from "./api";
import { ExecutionSettings, Evidence } from "./ResearchEvidence";
export function ContractSkills() {
  const [rows, S] = useState<Item[]>([]),
    [err, E] = useState("");
  useEffect(() => {
    api("/finance/multi-agent/skills")
      .then(S)
      .catch((e) => E(e.message));
  }, []);
  return (
    <section className="panel">
      <h2>内置研究 Skill</h2>
      <div className="sandbox-grid">
        {rows.map((r) => (
          <article key={r.id}>
            <h3>{r.name}</h3>
            <code>{r.id}</code>
            <p>
              只读 · v{r.version} · {r.entrypoint}
            </p>
            <details>
              <summary>输入与输出契约</summary>
              <pre>
                {JSON.stringify([r.input_schema, r.output_schema], null, 2)}
              </pre>
            </details>
          </article>
        ))}
      </div>
      {err}
    </section>
  );
}
export function ContractResearch() {
  const [q, Q] = useState("结合平安银行年报，按动量分析并检查集中持仓风险"),
    [opt, O] = useState<Item>({
      strategy_template: "score_weighted_long_only",
      execution_constraints: {},
    }),
    [top, T] = useState(2),
    [res, R] = useState<Item>(),
    [busy, B] = useState(false),
    [msg, M] = useState(""),
    [plan, P] = useState("");
  const Speech =
    (window as any).SpeechRecognition ??
    (window as any).webkitSpeechRecognition;
  function mic() {
    const rec = new Speech();
    rec.lang = "zh-CN";
    rec.interimResults = true;
    rec.onresult = (e: any) =>
      Q(Array.from(e.results, (r: any) => r[0].transcript).join(""));
    rec.onerror = () => M("语音输入不可用，请键入研究指令");
    rec.start();
  }
  async function run() {
    B(true);
    M("");
    P("");
    R(undefined);
    try {
      R(
        await api("/finance/multi-agent/analyze", {
          query: q,
          top_k: top,
          ...opt,
        }),
      );
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="panel">
        <h2>多 Agent 协作</h2>
        <label>
          研究指令
          <input value={q} onChange={(e) => Q(e.target.value)} />
        </label>
        {Speech && (
          <button aria-label="语音输入" onClick={mic}>
            🎙 语音输入
          </button>
        )}
        <ExecutionSettings value={opt} onChange={O} />
        <div className="toolbar">
          <label>
            策略单票权重上限
            <input
              type="number"
              min="0.01"
              max="1"
              step="0.05"
              value={opt.max_weight ?? 0.25}
              onChange={(e) => O({ ...opt, max_weight: +e.target.value })}
            />
          </label>
          <label>
            候选数量
            <input
              type="number"
              min={1}
              max={30}
              value={top}
              onChange={(e) => T(+e.target.value)}
            />
          </label>
          <button
            disabled={busy || !q.trim()}
            onClick={run}
            className="primary"
          >
            {busy ? "正在研究…" : "发起协作研究"}
          </button>
        </div>
        {msg && <p role="status">{msg}</p>}
      </section>
      {res && (
        <section className="panel contract-result">
          <h2>协作研究结果</h2>
          <p className="stagebar">
            并行情报与技术分析　→　确定性策略合成　→　风控裁决
          </p>
          <div className="sandbox-grid">
            <article>
              <h3>情报分析师</h3>
              {res.intelligence_analyst.news.map((n: Item) => (
                <p key={n.event_id}>
                  {n.text} · {n.publish_date}
                </p>
              ))}
              {res.intelligence_analyst.risks.join(" ")}
              {res.intelligence_analyst.paths
                .slice(-2)
                .map((p: Item, i: number) => (
                  <small key={i}>
                    {p.nodes.join(" → ")}　{p.score.toPrecision(3)}
                    <br />
                  </small>
                ))}
            </article>
            <article>
              <h3>技术分析师</h3>
              <code>{res.technical_analyst.formula}</code>
              <p>
                平均 Rank IC{" "}
                {res.technical_analyst.metrics.rank_ic_mean?.toFixed(4) ?? "—"}
                　成本 ¥
                {res.technical_analyst.backtest.total_transaction_cost?.toFixed(
                  2,
                ) ?? "—"}
              </p>
              <Evidence trace={res.technical_analyst.transparency} />
            </article>
          </div>
          <h3>
            策略引擎 · 证据评分 {Math.round(res.strategy_engine.confidence_score)}
          </h3>
          <p>技术权重 80%　事件权重 20%</p>
          <Evidence data={res.strategy_engine} />
          <h3>风控总监 · 逐笔裁决</h3>
          {res.risk_director.items.map((r: Item) => (
            <div className="evidence-line" key={r.symbol}>
              <b>
                {r.name}　{r.risk_status}
              </b>
              <span>
                {r.raw_shares} → {r.approved_shares} 股
              </span>
              <small>{r.risk_reason}</small>
            </div>
          ))}
          <h3>Skill 调用轨迹</h3>
          {res.tool_trace.map((t: Item) => (
            <details key={t.skill}>
              <summary>
                {t.name} · {t.duration_ms} ms
              </summary>
              <pre>{JSON.stringify(t, null, 2)}</pre>
            </details>
          ))}
          <button
            onClick={async () => {
              try {
                P(
                  (
                    await api(
                      "/finance/multi-agent/runs/" + res.run_id + "/plan",
                      {},
                    )
                  ).id,
                );
              } catch (e) {
                M((e as Error).message);
              }
            }}
          >
            转为每日调仓信号清单
          </button>
          {plan && (
            <a href={"/studio/watchlist?plans=1&plan_id=" + plan}>
              {" "}
              查看调仓清单
            </a>
          )}
        </section>
      )}
    </>
  );
}
