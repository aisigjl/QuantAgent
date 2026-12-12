import {Evidence} from "./ResearchEvidence";
import {useDraft,confirmAction} from "./DeskTools";
import { useState, useEffect } from "react";
import {
  Bar,
  BarChart,
  Cell,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from "recharts";
import { ChartTooltip } from "./ChartTooltip";
import { api } from "./api";
import type { Item } from "./api";
import { Hint } from "./StudyVisuals";
const root = "/finance/factors",
  examples = [
    "10日涨幅靠前且20日波动率较低",
    "5日缩量回调反转",
    "20日动量叠加正面公告",
  ];
import {handoff} from "./handoff";
export function FactorWorkshop() {
  const [tab, T] = useState(new URLSearchParams(location.search).get("playbook")==="lowvol"?"AI 自定义因子":"内置因子超市"),
    [catalog, C] = useState<Item[]>([]),
    [group, G] = useState("全部分类"),
    [basket, B] = useState<Record<string, number>>({}),
    [prompt, P] = useState(examples[0]),
    [draft, D] = useDraft<Item|undefined>("factor-draft",undefined),
    [report, R] = useState<Item>(),
    [period, H] = useState(0),
    [industry,Industry]=useState(""),[industries,Industries]=useState<string[]>([]),
    [pools, Pools] = useState<Item[]>([]),
    [datasets, Sets] = useState<Item[]>([]),
    [dataset, S] = useState(""),
    [name, N] = useState("我的因子组合"),
    [editId, E] = useState(""),
    [active, A] = useState<Item>(),
    [busy, Q] = useState(false),
    [message, M] = useState("");
  async function refresh() {
    C(await api(root + "/catalog"));
  }
  useEffect(() => {
    api("/finance/industries").then(Industries).catch(e=>M(e.message));
    api("/finance/pools").then(Pools).catch(e=>M(e.message));
    refresh().catch((e) => M(e.message));
    api("/finance/quant/datasets")
      .then(Sets)
      .catch((e) => M(e.message));
  }, []);
  async function act(fn: () => Promise<void>) {
    Q(true);
    M("");
    try {
      await fn();
    } catch (e) {
      M((e as Error).message);
    } finally {
      Q(false);
    }
  }
  const named = (id: string) =>
    catalog.find((f) => f.factor_id === id)?.name || id;
  const summary = Object.entries(basket)
    .map(
      ([id, w]) =>
        named(id) + " " + (w < 0 ? "反向" : "正向") + " " + Math.abs(w) + " 倍",
    )
    .join("，");
  const combined = {
    composite_factors: Object.fromEntries(
      Object.entries(basket).filter(([, w]) => w !== 0),
    ),
  };
  async function check(selection: Item, label: string) {
    await act(async () => {
      R(
        await api(root + "/checkup", {
          ...selection,industry:industry||null,
          dataset_id: dataset || null,
        }),
      );
      H(0);
      A({ selection, label });
      requestAnimationFrame(() =>
        document
          .getElementById("factor-result")
          ?.scrollIntoView({ block: "start" }),
      );
    });
  }
  async function generate() {
    await act(async () => {
      const r = await api(root + "/draft", { prompt, use_model: true });
      if (r.status === "unrecognized") {
        D(undefined);
        M("请参考下方示例描述窗口、涨幅或波动。");
      } else D(r);
    });
  }
  useEffect(()=>{
    if(new URLSearchParams(location.search).get("playbook")!=="lowvol")return;
    let active=true;
    void act(async()=>{const r=await api(root+"/draft",{prompt:examples[0],use_model:false});if(!active)return;D(r);await check({dsl_expression:r.dsl_expression},r.name)});
    return ()=>{active=false};
  },[]);
  const result = report?.periods[period];
  return (
    <>
      <div className="toolbar tab-strip">
        {["内置因子超市", "AI 自定义因子", "我的因子库"].map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            onClick={() => {
              T(t);
              M("");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      <div className="workshop-layout">
        <section className="panel">
          <h2>{tab}</h2>
          {tab === "AI 自定义因子" ? (
            <>
              <label>
                用自己的话描述因子
                <textarea
                  value={prompt}
                  onChange={(e) => {
                    P(e.target.value);
                    D(undefined);
                  }}
                />
              </label>
              <div className="toolbar">
                {examples.map((s) => (
                  <button
                    key={s}
                    onClick={() => {
                      P(s);
                      D(undefined);
                    }}
                  >
                    {s}
                  </button>
                ))}
              </div>
              <button className="generate-factor" disabled={busy} onClick={generate}>
                生成因子方案
              </button>
              {draft && (
                <>
                  <label>
                    因子名称
                    <input
                      value={draft.name}
                      onChange={(e) => D({ ...draft, name: e.target.value })}
                    />
                  </label>
                  <ol>
                    {draft.logic_steps?.map((s: string, i: number) => (
                      <li key={i}>{s}</li>
                    ))}
                  </ol>
                  <b>
                    {draft.validation_status === "passed"
                      ? "✓ 已通过无未来函数安全校验"
                      : "公式已修改，请重新校验"}
                  </b>
                  <details>
                    <summary>查看底层公式（DSL）</summary>
                    <textarea
                      value={draft.dsl_expression}
                      onChange={(e) =>
                        D({
                          ...draft,
                          dsl_expression: e.target.value,
                          validation_status: "pending",
                        })
                      }
                    />
                    <button
                      onClick={() =>
                        act(async () => {
                          await api(root + "/validate", {
                            dsl_expression: draft.dsl_expression,
                          });
                          D({ ...draft, validation_status: "passed" });
                        })
                      }
                    >
                      重新校验
                    </button>
                  </details>
                  <div className="toolbar">
                    <button
                      disabled={busy}
                      onClick={() =>
                        check(
                          { dsl_expression: draft.dsl_expression },
                          draft.name,
                        )
                      }
                    >
                      立即体检效果
                    </button>
                    <button
                      disabled={busy}
                      onClick={() =>
                        act(async () => {
                          await api(root, {
                            id: draft.id,
                            name: draft.name,
                            raw_prompt: draft.raw_prompt,
                            dsl_expression: draft.dsl_expression,
                            plain_explanation: draft.plain_explanation,
                          });
                          await refresh();
                          D(undefined);T("我的因子库");
                        })
                      }
                    >
                      保存到我的因子库
                    </button>
                  </div>
                </>
              )}
            </>
          ) : (
            <>
              {tab === "内置因子超市" && (
                <select
                  aria-label="因子分类"
                  value={group}
                  onChange={(e) => G(e.target.value)}
                >
                  {[
                    "全部分类",
                    "趋势动量",
                    "波动风险",
                    "量价异动",
                    "公告事件",
                  ].map((g) => (
                    <option key={g}>{g}</option>
                  ))}
                </select>
              )}
              <div className="factor-grid">
                {catalog
                  .filter((f) =>
                    tab === "我的因子库"
                      ? f.source === "custom"
                      : f.source === "builtin" &&
                        (group === "全部分类" || group === f.category_label),
                  )
                  .map((f) => {
                    const combo =
                      Object.keys(f.composite_factors || {}).length > 0;
                    function edit(copy: boolean) {
                      if (combo) {
                        B(f.composite_factors);
                        N(f.name + (copy ? " 副本" : ""));
                        E(copy ? "" : f.id);
                      } else {
                        T("AI 自定义因子");
                        P(f.raw_prompt);
                        D({
                          ...f,
                          id: copy ? undefined : f.id,
                          name: f.name + (copy ? " 副本" : ""),
                          logic_steps: [f.plain_explanation],
                        });
                      }
                    }
                    return (
                      <article key={f.factor_id}>
                        <small>{f.tags.join(" · ")}</small>
                        <h3>{f.name}</h3>
                        <p>{f.plain_description}</p>
                        <p>{f.direction_hint}</p>
                        <div className="toolbar">
                          <button
                            disabled={busy}
                            onClick={() =>
                              check(
                                combo
                                  ? { composite_factors: f.composite_factors }
                                  : { factor_id: f.factor_id },
                                f.name,
                              )
                            }
                          >
                            一键体检
                          </button>
                          <button
                            onClick={() =>
                              B(
                                combo
                                  ? { ...basket, ...f.composite_factors }
                                  : {
                                      ...basket,
                                      [f.factor_id]: f.default_weight,
                                    },
                              )
                            }
                          >
                            加入组合
                          </button>
                          {f.source === "custom" && (
                            <>
                              <button onClick={() => edit(false)}>编辑</button>
                              <button onClick={() => edit(true)}>复制</button>
                              <button
                                onClick={() =>
                                  act(async () => {
                                    if(!await confirmAction("删除自定义因子？"))return;
                                    await api(
                                      root + "/" + f.id,
                                      undefined,
                                      "DELETE",
                                    );
                                    await refresh();
                                    B((prev) =>
                                      Object.fromEntries(
                                        Object.entries(prev).filter(
                                          ([k]) => k !== f.id,
                                        ),
                                      ),
                                    );
                                  })
                                }
                              >
                                删除
                              </button>
                            </>
                          )}
                        </div>
                      </article>
                    );
                  })}
              </div>
            </>
          )}
        </section>
        <section className="panel">
          <h2>当前因子组合篮</h2>
          <label>
            检验数据包
            <select value={dataset} onChange={(e) => S(e.target.value)}>
              <option value="">内置年报冻结包</option>{pools.filter(p=>p.id!=="builtin_pingan_frozen").map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.title}
                </option>
              ))}
            </select>{pools.some(p=>p.id===dataset)&&<button disabled={busy} onClick={()=>act(async()=>{const p=pools.find(p=>p.id===dataset)!;const r=await api("/finance/market/sync-bars",{symbols:p.symbols});M("已处理 "+r.items.length+" 只证券")})}>同步池内日线</button>}
          </label>
          {pools.some(p=>p.id===dataset)&&<label>按行业筛选<select value={industry} onChange={e=>{Industry(e.target.value);R(undefined)}}><option value="">全部行业</option>{industries.map(v=><option key={v}>{v}</option>)}</select></label>}
          {Object.entries(basket).map(([id, w]) => (
            <div key={id}>
              <label>
                {named(id)}　{w}
                <input
                  type="range"
                  min="-2"
                  max="2"
                  step=".5"
                  style={{ accentColor: w < 0 ? "#df877e" : "#71ceab" }}
                  value={w}
                  onChange={(e) => B({ ...basket, [id]: +e.target.value })}
                />
              </label>
              <button
                onClick={() =>
                  B(
                    Object.fromEntries(
                      Object.entries(basket).filter(([k]) => k !== id),
                    ),
                  )
                }
              >
                移除
              </button>
            </div>
          ))}
          <p>{summary || "从左侧选择要比较的因子。"}</p>
          {Object.keys(combined.composite_factors).length > 0 && (
            <>
              <label>
                组合名称
                <input value={name} onChange={(e) => N(e.target.value)} />
              </label>
              <div className="toolbar">
                <button
                  disabled={busy}
                  onClick={() => check(combined, summary)}
                >
                  组合一键体检
                </button>
                <button
                  onClick={() =>
                    act(async () => {
                      await api(root, {
                        ...combined,
                        id: editId || null,
                        name,
                        plain_explanation: summary,
                      });
                      await refresh();
                      T("我的因子库");
                    })
                  }
                >
                  保存组合
                </button>
                <button
                  onClick={() =>
                    handoff("/studio/research", combined, summary, dataset)
                  }
                >
                  带入研究工作台 →
                </button>
                <button
                  onClick={() =>
                    handoff("/studio/sandbox", combined, summary, dataset)
                  }
                >
                  转为纸面交易
                </button>
              </div>
            </>
          )}
        </section>
      </div>
      {message && (
        <p role="alert" className="notice">
          {message}
        </p>
      )}
      {report?.needs_sync&&active&&<section id="factor-result" className="panel"><h2>当前池内尚未同步足够历史日线</h2><p>{report.symbols.length?"同步行情后可继续体检。":"该行业在此股票池内没有标的，请切换行业。"}</p><button disabled={busy||!report.symbols.length} onClick={()=>act(async()=>{await api("/finance/market/sync-bars",{symbols:report.symbols,lookback_days:180});await check(active.selection,active.label)})}>同步并继续体检</button></section>}
      {result && !report?.needs_sync && active && (
        <section id="factor-result" className="panel">
          <Evidence trace={report?.transparency}/><h2>{active.label} · 因子体检</h2><article className="impact"><small>{result.security_count} 只证券 · 披露日校验 available_date ≤ t</small><h3>一句话看懂结果</h3><p>{result.plain_language}</p></article>
          <div className="toolbar">
            {report!.periods.map((v: Item, i: number) => (
              <button key={i} aria-pressed={period === i} onClick={() => H(i)}>
                {v.horizon} 日
              </button>
            ))}
          </div>
          <p>
            <b className={"pill rating-"+result.rating}>
              {
                (
                  {
                    effective: "有效",
                    watch: "观察",
                    weak_or_insufficient: "偏弱或样本不足",
                  } as Item
                )[result.rating]
              }
            </b>
            　{result.plain_summary}
          </p>
          <div className="stat-strip">
            {[
              ["rank_ic", "Rank IC", "因子与未来收益的排名相关性"],
              ["ic", "IC", "因子与未来收益的线性相关性"],
              ["coverage_ratio", "覆盖率", "有数据的标的占比"],
              ["valid_dates", "有效日期", "可计算相关性的日期数"],
            ].map(([k, l, h]) => (
              <div key={k}>
                <small>
                  {l}
                  <Hint text={h} />
                </small>
                <strong>
                  {result.metrics[k]?.toLocaleString("zh-CN", {
                    maximumFractionDigits: 3,
                  }) ?? "样本不足"}
                </strong>
              </div>
            ))}
          </div>
          <div className="sandbox-grid">
            {[
              [result.daily_ic_series, "date", "rank_ic", "逐日 Rank IC"],
              [
                result.quantile_returns,
                "group_label",
                "avg_return",
                "分层平均收益",
              ],
            ].map(([rows, x, y, title]) => (
              <div key={title}>
                <h3>{title}</h3>
                <ResponsiveContainer width="100%" height={195}>
                  <BarChart data={rows} margin={{left:4,right:12,top:10,bottom:8}}>
                    <XAxis dataKey={x} minTickGap={40} tickMargin={10} padding={{left:18,right:12}} tickFormatter={v=>x==="date"?String(v).slice(5):v}/>
                    <YAxis width={48} />
                    <ChartTooltip />
                    <Bar dataKey={y}>
                      {rows.map((r: Item, i: number) => (
                        <Cell
                          key={i}
                          fill={r[y] >= 0 ? "#66bea4" : "#dc8077"}
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            ))}
          </div>
          <button
            onClick={() =>
              handoff(
                "/studio/research",
                active.selection,
                active.label,
                dataset,
              )
            }
          >
            带入研究工作台做策略回测 →
          </button>
        </section>
      )}
    </>
  );
}
