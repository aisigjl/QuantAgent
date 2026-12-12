import {FactorStudio} from "./FactorStudio";
import { ListChecks, Play, Repeat2, SlidersHorizontal } from "lucide-react";
import { lazy, Suspense, useEffect, useState } from "react";
import { api, ApiError, type Item } from "./api";
import { TargetUniversePicker } from "./TargetUniversePicker";
import BacktestPipeline from "./BacktestPipeline";
import { BacktestSummary } from "./BacktestSummary";
import { MetricHelp } from "./MetricHelp";
const Comparison = lazy(() => import("./ReturnComparison"));
const tabs: Record<string, string> = {
  strategy: "策略回测与对比",
  factors: "因子工坊",
};
const names = (rows: Item[]) =>
  rows.map((r) => r.name + " " + r.symbol).join("、");
export default function StrategyLab() {
  const [parameters,setParameters]=useState<Record<string,number>>({rebalance:5,max_weight:.25,stop_pct:.08,commission:.00025,slippage_bps:10});
  const [tab, T] = useState(
      new URLSearchParams(location.search).get("tab") || "strategy",
    ),
    [stocks, S] = useState<Item[]>([]),
    [start, Start] = useState(""),
    [end, End] = useState(""),
    [factors, F] = useState<Item[]>([]),
    [dsl, D] = useState(""),
    [strategies, Strategies] = useState<Item[]>([]),
    [compare, Compare] = useState(false),
    [compareIds, CompareIds] = useState<string[]>(['momentum', 'reversal']),
    [runs, Runs] = useState<Item[]>([]),
    [pipeline, Pipeline] = useState<Item[]>(),
    [current, Current] = useState(''),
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
    api("/finance/strategies/catalog").then(Strategies).catch(e => E(e.message));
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
    Runs([]);
    Pipeline(undefined);
    Current('');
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
  async function run(override?:string) {
    reset();
    await work(async () => {
      const request = (
        idea: string,
        expression?: string,
        weighting = "top_k_equal_weight",
        strategyId?: string,
      ) =>
        api("/finance/strategies/beginner", {
          idea,
          ...(pro?parameters:{}),strategy_id: strategyId,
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
        for (const id of override?["draft"]:selectedFactors) {
          const row = await request(id, id === "draft" ? override||dsl : undefined);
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
      const chosen = compare ? strategies.filter(s => compareIds.includes(s.id)) : strategies.filter(s => s.id === template);
      const results: Item[] = [];
      for (const strategy of chosen) {
        Current(strategy.name);
        O(undefined); Pipeline(undefined);
        try {
          const r = await request(strategy.idea, strategy.expression, strategy.weighting, strategy.id);
          const result = {...r, members: r.symbols.map((symbol: string) => stocks.find(v => v.symbol === symbol) || {symbol, name: symbol}), factorName: strategy.name};
          results.push({id: strategy.id, name: strategy.name, result});
          O(result); Pipeline(r.pipeline);
        } catch (e) {
          const err = e as ApiError;
          results.push({id: strategy.id, name: strategy.name, error: err.message, pipeline: err.pipeline});
          O(undefined); Pipeline(err.pipeline);
          if (!compare) E(err.message);
        }
        Runs([...results]);
      }
    });
  }
  const runButton = (
    <button
      className="primary"
      disabled={
        !stocks.length || stocks.some(r=>r.execution_supported===false || (r.currency && r.currency!=="CNY")) ||
        busy || (tab === "strategy" && (!strategies.length || (compare && compareIds.length < 2))) ||
        (!days && (!start || !end)) ||
        (tab === "factors" &&
          (!selectedFactors.length || stocks.length < 5))
      }
      onClick={()=>run()}
    >
      <Play aria-hidden="true" />
      {busy
        ? "计算中…"
        : tab === "paper"
          ? "创建纸面模拟盘"
          : tab === "factors"
            ? "用此因子立即回测"
            : compare ? "运行策略对比" : "运行回测"}
    </button>
  );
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
        {tab==="factors"&&<FactorStudio stocks={stocks} catalog={factors} reload={async()=>F(await api("/finance/factors/catalog"))} run={async expr=>{D(expr);chooseFactors(["draft"]);await run(expr)}}/>}
        <TargetUniversePicker
          value={stocks}
          onChange={(v) => {
            S(v);
            reset();
          }}
        />
        <section className={tab === "factors" ? "panel factor-workshop" : "panel"}>
          <div className="section-title">
            <h2>{tabs[tab]}</h2>
            {tab === "factors" && runButton}
            {tab === "strategy" && (
              <button aria-pressed={pro} onClick={() => P(!pro)}>
                <SlidersHorizontal aria-hidden="true" />
                {pro ? "新手模式" : "专业模式"}
              </button>
            )}
          </div>
          <div className="toolbar control-row backtest-fields">
            {tab === "factors" ? (
              <fieldset className="factor-options">
                <legend>选择因子</legend>
                <div className="factor-groups">
                  {["量价动量", "波动与风险", "估值与财务", "自定义公式","情感与事件"].map(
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
                                (f.category==="情感与事件"?4:f.factor_id.endsWith("_pit")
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
                </div>
                {selectedFactors.includes("draft") && (
                  <div className="factor-formula"><input
                    aria-label="自定义因子公式"
                    value={dsl}
                    onChange={(e) => {D(e.target.value); reset();}}
                  /><button type="button" onClick={() => {D('(close - ts_mean(close,20)) / ts_mean(close,20)'); chooseFactors(['draft']); reset();}}>填入合法示例</button><button type="button" onClick={async () => {
                    const expression = 'close.shift(-1) / close - 1';
                    D(expression); chooseFactors(['draft']); reset();
                    try {
                      const response = await fetch('/api/v1/finance/factors/validate', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dsl_expression:expression})});
                      E(response.status===422?'已拦截未来函数（HTTP 422）':'校验返回 HTTP '+response.status);
                    } catch { E('校验服务连接失败'); }
                  }}>测试未来函数拦截</button><small>点击回测执行 AST 静态校验；禁止未来数据与任意方法调用。</small></div>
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
                  {strategies.map((strategy) => (
                    <option key={strategy.id} value={strategy.id}>
                      {strategy.name}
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
            <div className="backtest-period" role="group" aria-label="回测区间">
              <span>回测区间</span>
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
            </div>
            {!days && (
              <>
                <label>
                  起始日期
                  <input
                    type="date"
                    value={start}
                    onChange={(e) => {Start(e.target.value); reset();}}
                  />
                </label>
                <label>
                  结束日期
                  <input
                    type="date"
                    value={end}
                    onChange={(e) => {End(e.target.value); reset();}}
                  />
                </label>
              </>
            )}
          </div>
          {tab === 'strategy' && <div className="strategy-explanation">
            <p>{strategies.find(s => s.id === template)?.description}</p>
            {pro&&<fieldset><legend>专业撮合参数</legend>{Object.entries(parameters).map(([key,v],i)=><label key={key}>{["调仓周期（交易日）","单票权重上限（比例）","止损比例","佣金率","滑点（基点）"][i]}<input type="number" step="any" value={v} onChange={e=>{setParameters({...parameters,[key]:Number(e.target.value)});reset()}}/></label>)}</fieldset>}
            {!pro&&<small>共同约束：每5日调仓、单标的目标仓位上限25%，剩余资金保留现金；叠加止损与风控。默认含佣金、税费、滑点及停牌/涨跌停约束。</small>}
            <label><input type="checkbox" checked={compare} onChange={e => {Compare(e.target.checked); reset();}} />同参数对比多个策略（2–4个）</label>
            {compare && <fieldset><legend>选择对比策略</legend>{strategies.map(s => <label key={s.id}>
              <input type="checkbox" checked={compareIds.includes(s.id)} disabled={!compareIds.includes(s.id) && compareIds.length >= 4} onChange={e => {CompareIds(e.target.checked ? [...compareIds, s.id] : compareIds.filter(id => id !== s.id)); reset();}} />{s.name}
            </label>)}<p>共用标的、本金和请求区间；每个结果显示实际区间。单个策略数据不足不会中断其他策略。</p></fieldset>}
          </div>}
          {tab === "factors" && stocks.length < 5 && (
            <p>
              截面因子检验至少需要 5 只标的。
              <button onClick={representative}>
                <Repeat2 aria-hidden="true" />一键切换代表池</button>
            </p>
          )}
          {tab !== "factors" && <>{runButton}<BacktestPipeline stages={pipeline} busy={busy} current={current}/></>}
        </section>
      </fieldset>
      {tab === 'strategy' && <>

        {runs.length > 1 && <section className="panel strategy-comparison"><h2>策略对比</h2>
          <p>点击某个策略查看对应的 Pipeline、净值和交易明细。不同实际区间的结果不能直接比较；历史收益不代表未来表现。</p>
          <div className="table-scroll"><table><thead><tr>{['策略','实际区间','累计收益','最大回撤','成交','详情'].map(v => <th key={v}>{v}</th>)}</tr></thead>
            <tbody>{runs.map(r => <tr key={r.id}>
              <td>{r.name}</td>
              <td>{r.result?.window?.join(' → ') || '未完成'}</td>
              <td>{r.result?.performance?.total_return == null ? '—' : (r.result.performance.total_return * 100).toFixed(2) + '%'}</td>
              <td>{r.result?.drawdown == null ? '—' : r.result.drawdown.toFixed(2) + '%'}</td>
              <td>{r.result?.trades?.length ?? '—'}</td>
              <td><button disabled={busy} onClick={() => {Current(r.name); O(r.result); Pipeline(r.result?.pipeline || r.pipeline); E(r.error || '');}}>{r.error ? '查看阻塞原因' : '查看结果'}</button>{r.error && <small>{r.error}</small>}</td>
            </tr>)}</tbody>
          </table></div>
        </section>}
      </>}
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
        <section className="panel" id="backtest-result"><details><summary>全部标的盈亏贡献</summary><table><tbody>{Object.entries(out.contributions||{}).map(([s,v])=><tr key={s}><td>{s}</td><td>{Number(v).toFixed(2)} 元</td></tr>)}</tbody></table></details>
          <BacktestSummary result={out} />
          <h2>本次检验标的（{out.members.length} 只）</h2>
          <p>{names(out.members)}</p>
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
                Runs(rows => rows.map(r => r.result?.experiment_id === out.experiment_id ? {...r, result: {...r.result, plan: plan.id}} : r));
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
                      <td>{r.side.toLowerCase() === "buy" ? "买入" : "卖出"}</td>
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
              Sortino {out.performance?.sortino?.toFixed(3) ?? "—"} · CVaR{" "}
              {out.performance?.cvar95 == null ? "—" : (out.performance.cvar95 * 100).toFixed(2) + "%"} · 胜率{" "}
              {out.performance?.win_rate == null ? "—" : (out.performance.win_rate * 100).toFixed(1) + "%"}
            </p>
          )}
        </section>
      )}
    </>
  );
}
