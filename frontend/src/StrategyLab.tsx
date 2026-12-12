import { ListChecks, Play, Repeat2, SlidersHorizontal } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { api, type Item } from "./api";
import { TargetUniversePicker } from "./TargetUniversePicker";
import { MetricHelp } from "./MetricHelp";
const Comparison = lazy(() => import("./ReturnComparison"));
const tabs: Record<string, string> = {
  strategy: "策略回测与对比",
  factors: "因子工坊",
};
const templates: Record<string, [string, string, string, string?]> = {
  crossover: [
    "均线相对强弱",
    "draft",
    "top_k_equal_weight",
    "ts_mean(close,5) / ts_mean(close,20) - 1",
  ],
  momentum: ["顺势追强", "mom_nd", "top_k_equal_weight"],
  dividend: [
    "低估高股息",
    "draft",
    "score_weighted_long_only",
    "cs_rank(dividend_yield) + cs_rank(1 / pe_ttm)",
  ],
  reversal: ["跌深反弹", "rev_short_nd", "top_k_equal_weight"],
  defensive: [
    "稳健控回撤",
    "draft",
    "drawdown_guard_defensive",
    "-ts_std(ts_return(close,1),20)",
  ],
};
const names = (rows: Item[]) =>
  rows.map((r) => r.name + " " + r.symbol).join("、");
export default function StrategyLab() {
  const [tab, T] = useState(
      new URLSearchParams(location.search).get("tab") || "strategy",
    ),
    [stocks, S] = useState<Item[]>([]),
    [start, Start] = useState(""),
    [end, End] = useState(""),
    [factors, F] = useState<Item[]>([]),
    [dsl, D] = useState(""),
    [template, Template] = useState("crossover"),
    [selectedFactors, chooseFactors] = useState<string[]>(["mom_nd"]),
    [evaluations, setEvaluations] = useState<Item[]>([]),
    [capital, C] = useState(100000),
    [days, Y] = useState(250),
    [pro, P] = useState(false),
    [out, O] = useState<Item>(),
    [busy, B] = useState(false),
    [error, E] = useState("");
  useEffect(() => {
    representative();
    api("/finance/factors/catalog")
      .then(F)
      .catch((e) => E(e.message));
  }, []);
  function representative() {
    api("/finance/pools")
      .then((p: Item[]) =>
        S(p.find((v) => v.id === "hs300_core_sample")?.members || []),
      )
      .catch((e) => E(e.message));
  }
  function tabTo(t: string) {
    T(t);
    history.replaceState(null, "", "?tab=" + t);
  }
  function reset() {
    O(undefined);
    setEvaluations([]);
    E("");
  }
  async function work(fn: () => Promise<void>) {
    B(true);
    E("");
    try {
      await fn();
    } catch (e) {
      E((e as Error).message);
    } finally {
      B(false);
    }
  }
  const symbols = stocks.map((r) => r.symbol);
  async function run() {
    reset();
    await work(async () => {
      const request = (
        idea: string,
        expression?: string,
        weighting = "top_k_equal_weight",
      ) =>
        api("/finance/strategies/beginner", {
          idea,
          strategy_template: weighting,
          symbols,
          dsl_expression: expression,
          capital,
          sessions: days || 250,
          start_date: start || null,
          end_date: end || null,
        });
      if (tab === "factors") {
        const results: Item[] = [];
        for (const id of selectedFactors) {
          const row = await request(id, id === "draft" ? dsl : undefined);
          results.push({
            id,
            rank_ic: row.rank_ic,
            icir: row.icir, rank_icir: row.rank_icir, groups: row.factor_groups,
            profit: row.profit,
            drawdown: row.drawdown,
          });
        }
        setEvaluations(results);
        return;
      }
      const [, idea, weighting, expression] = templates[template];
      const r = await request(idea, expression, weighting);
      O({
        ...r,
        members: r.symbols.map((s: string) =>
          stocks.find((v) => v.symbol === s),
        ),
        factorName: templates[template][0],
      });
    });
  }
  return (
    <>
      <h1>策略与因子</h1>
      <div className="toolbar tab-strip">
        {Object.entries(tabs).map(([k, n]) => (
          <button
            disabled={busy}
            aria-pressed={tab === k}
            key={k}
            onClick={() => tabTo(k)}
          >
            {n}
          </button>
        ))}
      </div>
      <fieldset
        disabled={busy}
        style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}
      >
        <TargetUniversePicker
          value={stocks}
          onChange={(v) => {
            S(v);
            reset();
          }}
        />
        <section className="panel">
          <div className="section-title">
            <h2>{tabs[tab]}</h2>
            {tab === "strategy" && (
              <button aria-pressed={pro} onClick={() => P(!pro)}>
                <SlidersHorizontal aria-hidden="true" />
                {pro ? "新手模式" : "专业模式"}
              </button>
            )}
          </div>
          <div className="toolbar">
            {tab === "factors" ? (
              <fieldset>
                <legend>选择因子</legend>
                {["量价动量", "波动与风险", "估值与财务", "自定义公式"].map(
                  (group, i) => (
                    <fieldset key={group}>
                      <legend>{group}</legend>
                      {(i === 3
                        ? [
                            {
                              factor_id: "draft",
                              name: "自定义公式（AST 校验）",
                            },
                          ]
                        : factors.filter(
                            (f) =>
                              f.applicable_regime &&
                              (f.factor_id.endsWith("_pit")
                                ? 2
                                : f.category === "波动"
                                  ? 1
                                  : 0) === i,
                          )
                      ).map((f) => (
                        <label key={f.factor_id}>
                          <input
                            type="checkbox"
                            checked={selectedFactors.includes(f.factor_id)}
                            onChange={(e) => {
                              chooseFactors(
                                e.target.checked
                                  ? [...selectedFactors, f.factor_id]
                                  : selectedFactors.filter(
                                      (id) => id !== f.factor_id,
                                    ),
                              );
                              setEvaluations([]);
                            }}
                          />
                          {f.name}
                        </label>
                      ))}
                    </fieldset>
                  ),
                )}
                {selectedFactors.includes("draft") && (
                  <><input
                    aria-label="自定义因子公式"
                    value={dsl}
                    onChange={(e) => {D(e.target.value); reset();}}
                  /><button type="button" onClick={() => {D('(close - ts_mean(close,20)) / ts_mean(close,20)'); chooseFactors(['draft']); reset();}}>填入合法示例</button><button type="button" onClick={() => {D('close.shift(-1) / close - 1'); chooseFactors(['draft']); reset();}}>测试未来函数拦截</button><small>点击回测执行 AST 静态校验；禁止未来数据与任意方法调用。</small></>
                )}
              </fieldset>
            ) : (
              <label>
                策略模板
                <select
                  value={template}
                  onChange={(e) => {
                    Template(e.target.value);
                    reset();
                  }}
                >
                  {Object.entries(templates).map(([key, v]) => (
                    <option key={key} value={key}>
                      {v[0]}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              本金（元）
              <input
                type="number"
                value={capital}
                onChange={(e) => {
                  C(+e.target.value);
                  reset();
                }}
              />
            </label>
            <div className="toolbar">
              {[
                ["近 3 月", 60],
                ["近 1 年", 250],
                ["自定义日期", 0],
              ].map(([name, n]) => (
                <button
                  key={name}
                  aria-pressed={days === n}
                  onClick={() => {
                    Y(Number(n));
                    Start("");
                    End("");
                    reset();
                  }}
                >
                  {name}
                </button>
              ))}
            </div>
            {!days && (
              <>
                <label>
                  起始日期
                  <input
                    type="date"
                    value={start}
                    onChange={(e) => Start(e.target.value)}
                  />
                </label>
                <label>
                  结束日期
                  <input
                    type="date"
                    value={end}
                    onChange={(e) => End(e.target.value)}
                  />
                </label>
              </>
            )}
          </div>
          {tab === "factors" && stocks.length < 5 && (
            <p>
              截面因子检验至少需要 5 只标的。
              <button onClick={representative}>
                <Repeat2 aria-hidden="true" />一键切换代表池</button>
            </p>
          )}
          <button
            className="primary"
            disabled={
              !stocks.length || stocks.some(r=>r.execution_supported===false || (r.currency && r.currency!=="CNY")) ||
              busy ||
              (!days && (!start || !end)) ||
              (tab === "factors" &&
                (!selectedFactors.length || stocks.length < 5))
            }
            onClick={run}
          >
            <Play aria-hidden="true" />
            {busy
              ? "计算中…"
              : tab === "paper"
                ? "创建纸面模拟盘"
                : tab === "factors"
                  ? "用此因子立即回测"
                  : "运行回测"}
          </button>
        </section>
      </fieldset>
      {tab === "factors" && evaluations.length > 0 && (
        <section>
          <h3>因子检验</h3>
          {evaluations.map((r) => (
            <article className="panel" key={r.id}><p>
              {factors.find((f) => f.factor_id === r.id)?.name || "自定义因子"}{" "}
              · Rank IC<MetricHelp name="Rank IC" /> {r.rank_ic?.toFixed(2) ?? "截面样本不足"} · ICIR<MetricHelp name="ICIR" /> {r.icir?.toFixed(2) ?? "样本不足或方差为零"} · Rank ICIR<MetricHelp name="Rank ICIR" /> {r.rank_icir?.toFixed(2) ?? "—"} · 收益{" "}
              {r.profit} 元 · 最大回撤<MetricHelp name="最大回撤" />{" "}
              {r.drawdown == null ? "—" : r.drawdown.toFixed(2) + "%"}
            </p>{r.groups && <><div style={{display:'flex',gap:'1rem'}}>{[['top20','Top 20%'],['bottom20','Bottom 20%']].map(([key,label]) => {
              const value=r.groups[key];
              const height=value == null ? 0 : Math.abs(value)/Math.max(Math.abs(r.groups.top20 ?? 0),Math.abs(r.groups.bottom20 ?? 0),0.0001)*70;
              return <div key={key} style={{flex:1,textAlign:'center'}}><strong>{value == null ? '—' : (value*100).toFixed(2)+'%'}</strong><div role="img" aria-label={label+'收益 '+(value == null ? '暂无数据' : (value*100).toFixed(2)+'%')} style={{height:150,position:'relative'}}><div style={{position:'absolute',top:75,width:'100%',borderTop:'1px solid #988b7c'}}/><small style={{position:'absolute',top:76,left:0}}>0%</small><div style={{position:'absolute',top:value>=0?75-height:75,height,background:key==='top20'?'#8C4A32':'#d4c2a4',left:'20%',width:'60%'}}/></div><span>{label}</span></div>;
            })}</div><small>{r.groups.basis} · {r.groups.valid_dates} 个有效截面；ICIR 未年化</small></>}</article>
          ))}
        </section>
      )}
      {error && <p role="alert" style={{border:"1px solid #9b3b32",padding:12,color:"#9b3b32"}}>{error}</p>}
      {tab === "strategy" && out && (
        <section className="panel" id="backtest-result">
          <div className="market-strip">{[
            ['累计收益',out.performance.total_return,'%'],['年化收益率',out.performance.annual_return,'%'],['夏普比率（Sharpe）',out.performance.sharpe,''],['最大回撤',out.drawdown/100,'%'],['相对沪深300超额收益',out.excess_return,'%']
          ].map(([label,value,unit])=><article key={label as string}><small>{label}<MetricHelp name={String(label)} /></small><strong>{value == null ? '—' : (Number(value)*(unit==='%'?100:1)).toFixed(2)+unit}</strong></article>)}</div>
          <small>日胜率 {out.performance.win_rate == null ? '—' : (out.performance.win_rate*100).toFixed(2)+'%'} · 成交 {out.trades?.length || 0} 笔 · 夏普按252交易日年化，无风险利率0；超额收益为累计收益差，非回归 Alpha。</small>
          {out.warnings?.map((message: string) => <p role="status" key={message}>{message}</p>)}
          <h2>本次检验标的（{out.members.length} 只）</h2>
          <p>{names(out.members)}</p>
          <p>
            {out.factorName} · {out.sessions} 个交易日 · 累计收益 {out.profit}{" "}
            元
          </p>
          <button className="primary"
            disabled={busy}
            onClick={() =>
              work(async () => {
                const account = await api("/finance/paper/portfolios", {
                  name: out.factorName + " · 冻结实验",
                  experiment_id: out.experiment_id,
                });
                const plan = await api("/finance/rebalance-plans/generate", {
                  portfolio_id: account.id,
                  target_ledger_id: "real_synced",
                });
                O({ ...out, plan: plan.id });
              })
            }
            hidden={!!out.plan}
          >
            <ListChecks aria-hidden="true" />
            生成调仓清单
          </button>
          {out.plan && <p>已生成清单，可在「我的资产与复盘」查看。</p>}
          <Suspense>
            <Comparison result={out} />
          </Suspense>
          <details>
            <summary>交易明细（{out.trades?.length || 0} 笔）</summary>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      "日期",
                      "标的",
                      "方向",
                      "股数",
                      "成交价（元）",
                      "费用（元）",
                    ].map((v) => (
                      <th key={v}>{v}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {out.trades?.map((r: Item, i: number) => (
                    <tr key={i}>
                      <td>{r.date}</td>
                      <td>{r.ticker}</td>
                      <td>{r.side === "BUY" ? "买入" : "卖出"}</td>
                      <td>{r.quantity}</td>
                      <td>{r.price}</td>
                      <td>{r.fee}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
          <h3>选股打分与排名</h3>
          {Object.entries(out.scores)
            .sort((a, b) => Number(b[1]) - Number(a[1]))
            .map(([s, v], i) => (
              <p key={s}>
                {i + 1}. {stocks.find((r) => r.symbol === s)?.name} {s} ·{" "}
                {v == null ? "暂无数据" : Number(v).toFixed(4)}
              </p>
            ))}
          <p>
            Rank IC<MetricHelp name="Rank IC" /> ·{" "}
            {out.rank_ic == null
              ? "横截面有效样本不足"
              : out.rank_ic.toFixed(3)}
          </p>
          {pro && (
            <p>
              Sortino {out.performance.sortino?.toFixed(3)} · CVaR{" "}
              {Number(out.performance.cvar95 * 100).toFixed(2)}% · 胜率{" "}
              {Number(out.performance.win_rate * 100).toFixed(1)}%
            </p>
          )}
        </section>
      )}
    </>
  );
}
