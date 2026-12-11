import {Costs,ExecutionSettings,Evidence} from "./ResearchEvidence";
import {useDraft} from "./DeskTools";
import {Robustness} from "./ExperimentReview";
import {incoming} from "./handoff";
import {ResearchSkills} from "./ResearchSkills";
import React, { useEffect, useRef, useState } from "react";
import { ResearchDatasets } from "./ResearchDatasets";
import { pageLink } from "./Product";
import { StrategyInput } from "./StrategyInput";
import { FactorChart, StrategyChart, Hint, explanations } from "./StudyVisuals";
import { AuditDrawer } from "./AuditDrawer";
import { api, Item } from "./api";

const tabs = ["数据与证据", "因子研究", "策略实验", "Agent 协作", "报告与复盘"];
const names: Record<string, string> = {
  timing: "动量择时",
  rank: "动量排序",
  reversal: "反向排序",
  overlay: "排名加新闻过滤",
  equal: "等权基准",
};
const defaultWeights = { "tech.return_20d": 1, "tech.volatility_20d": -1 };
function disclosureTime(value?: string) {
  return value
    ? new Intl.DateTimeFormat("zh-CN", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Shanghai",
      }).format(new Date(value))
    : "未知";
}
function initialDate(data: Item): string {
  const available = Date.parse(data.event.available_at);
  return (
    data.calendar.find(
      (day: string) => Date.parse(day + "T15:00:00+08:00") >= available,
    ) || data.calendar[0]
  );
}
const accountKey = (a: Item) => a.id + "@" + a.version;
const states: Record<string, string> = {
  eligible: "通过",
  limited: "限量",
  blocked: "阻断",
  hold: "维持",
};
const fmt = (x: number | null, n = 4) =>
  x == null ? "样本不足" : Number(x).toFixed(n);
function StrategyComparison({
  results,
  graph,
  bundle,
  sourceUrl,
}: {
  results: Item;
  graph: Item;
  bundle: Item;
  sourceUrl: string;
}) {
  const [pair, setPair] = useState("overlay");
  const compared = results[pair];
  const byDay = new Map<string, Item>(
    compared.signals.map((s: Item) => [s.signal_date, s]),
  );
  const name = (id: string) => bundle.markets[id]?.name || id;
  const selection = (ids: string[]) =>
    ids.length ? ids.map(name).join("、") : "空仓";
  const changed = results.rank.signals.flatMap((rank: Item) => {
    const other = byDay.get(rank.signal_date);
    if (
      !other ||
      (rank.selected.length === other.selected.length &&
        rank.selected.every((t: string) => other.selected.includes(t)))
    )
      return [];
    return [{ rank, other }];
  });
  return (
    <section>
      <h4>比较调仓选择</h4>
      <label>
        对照规则
        <select value={pair} onChange={(e) => setPair(e.target.value)}>
          <option value="overlay">动量排序与新闻过滤</option>
          <option value="timing">动量排序与正动量择时</option>
        </select>
      </label>
      <p>
        两组扣费收益相差 {fmt(compared.return_pct - results.rank.return_pct, 2)}{" "}
        个百分点（{names[pair]}减{names.rank}）。
      </p>
      <details>
        <summary>查看选股不同的共同信号日（{changed.length} 日）</summary>
        {changed.map(({ rank, other }: { rank: Item; other: Item }) => {
          const day = rank.signal_date;
          const blocked = rank.selected.filter((id: string) => {
            const impact = graph[day]?.values[id]?.["news.event_impact"];
            return (
              pair === "overlay" &&
              impact != null &&
              impact < compared.spec.negative_threshold
            );
          });
          return (
            <article key={day}>
              <b>
                {day} 收盘信号 · {rank.trade_date} 执行
              </b>
              <p>
                排序选中{selection(rank.selected)}。{names[pair]}选中
                {selection(other.selected)}。
              </p>
              {blocked.map((id: string) => (
                <p key={id}>
                  {name(id)} 的公告影响因子为{" "}
                  {fmt(graph[day].values[id]["news.event_impact"], 6)}
                  ，低于过滤阈值 {compared.spec.negative_threshold}。依据为《
                  {bundle.event.title}》。
                </p>
              ))}
              <a href={sourceUrl} target="_blank" rel="noreferrer">
                查看公告原文
              </a>
            </article>
          );
        })}
      </details>
    </section>
  );
}
export function AnnouncementResearch() {
  const training=new URLSearchParams(location.search).get("playbook")==="announcement";
  const [activeSource,setSource]=useState<Item>();
  const [execution,setExecution]=useState<Item>({});
  const [liveReport,setLiveReport]=useState<Item>();
  const [skillIds,setSkills]=useState<string[]>();
  const [workshop,setWorkshop]=useState(incoming);
  const [dataset, setDataset] = useState(workshop?.dataset||new URLSearchParams(location.search).get("dataset_id")||""),
    [ticker, setTicker] = useState("000001"),
    [stop, setStop] = useState(8),
    [universe, setUniverse] = useState<string[]>([]);
  const [sample, setSample] = useState<Item>(),
    [accounts, setAccounts] = useState<Item[]>([]),
    [account, setAccount] = useState(""),
    [factor, setFactor] = useState("tech.return_20d");
  const [run, setRun] = useState(
      location.pathname.match(/^\/studio\/runs\/([0-9a-f]{32})\/?$/)?.[1] || "",
    ),
    [report, setReport] = useState<Item>(),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  const [own, setOwn] = useState(false);
  const [audit, setAudit] = useState(false);
  const [progress, setProgress] = useState("正在读取任务状态…");
  const [readAttempt, setReadAttempt] = useState(0);
  const [rawPrompt, setRawPrompt] = useState<string | null>(null);
  const [interrupted, setInterrupted] = useState(false);
  const pending = useRef<{ path: string; body: Item } | null>(null);
  const generation = useRef(0);
  const readFailed = useRef(false);
  const [factorParams, setFactorParams] = useDraft<Record<string, number>>("research-params",{});
  const [tab, setTab] = useState(tabs[0]),
    [side, setSide] = useState("buy"),
    [qty, setQty] = useState(10000),
    [weights, setWeights] = useState<Record<string, number>>({}),
    [date, setDate] = useState(""),
    [halfLife, setHalfLife] = useDraft("research-half-life",5),
    [count, setCount] = useDraft("research-count",2),
    [rebalance, setRebalance] = useDraft("research-rebalance",5);
  useEffect(() => {
    let active = true;
    if (run) return;

    api(
      "/finance/quant/sample" +
        (dataset ? "?dataset_id=" + encodeURIComponent(dataset) : ""),
    )
      .then((s) => {
        if (active) {
          setSample(s);
          setUniverse(s.universe);
          if(!new URLSearchParams(location.search).has("event"))setSource({type:s.windows&&Object.keys(s.windows).length?"frozen_bundle":"pool",pool_id:dataset,title:s.event.title,symbols:s.universe});
          const wanted=new URLSearchParams(location.search).get("ticker");
          setTicker(wanted || s.event.origin);
          if(wanted&&!s.universe.includes(wanted))setError("当前数据包未覆盖 "+wanted+"，请导入覆盖该标的的数据包。");
          setDate(initialDate(s));
        }
      })
      .catch((e) => {
        if(active){setError(dataset?"所选数据集不可用，已回到默认示例。 "+e.message:e.message);if(dataset){setDataset("");setWorkshop(null);setSource(undefined)}}
      });
    return () => {
      active = false;
    };
  }, [dataset, run]);
  useEffect(() => {
    api("/finance/accounts")
      .then((a) => {
        setAccounts(a);
        const preferred =
          a.find((r: Item) => r.id === "real_synced") || a[0];
        if (preferred)
          setAccount((current) => current || accountKey(preferred));
      })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (!run) return;
    let active = true,
      timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      readFailed.current = false;
      try {
        const r = await api("/runs/" + run);
        if (!active) return;
        if (r.status === "succeeded") {
          if(r.tool_id==="research.live"){setLiveReport(r.input.report);setBusy(false);return}
          const result = await api("/finance/quant/runs/" + run);
          if (active) {
            const { bundle, settings, account: frozen } = result.study;
            setSample({
              ...bundle,
              catalog: { factors: result.study.catalog || [] },
              names: Object.fromEntries(
                Object.entries(bundle.markets).map(([id, market]) => [
                  id,
                  (market as Item).name,
                ]),
              ),
            });
            setDataset(settings.dataset_id || "");
            setUniverse(bundle.universe);
            setDate(training && bundle.calendar.includes("2024-03-14")?"2024-03-14":initialDate(bundle));
            setTicker(settings.proposal.ticker);
            setSide(settings.proposal.action);
            setQty(settings.proposal.quantity);
            setStop(settings.proposal.stop_price ?? 8);
            setFactor(settings.factor);
            setFactorParams(settings.factor_parameters || {});
            setWeights(settings.weights || {});
            setCount(settings.top_n);
            setRebalance(settings.rebalance);
            setHalfLife(settings.half_life);
            setAccount(accountKey(frozen));
            setReport(result);
            setBusy(false);
          }
        } else if (["queued", "running"].includes(r.status)) {
          setBusy(true);
          setProgress(
            r.status === "queued"
              ? "任务已受理，正在排队…"
              : "正在计算事件传导、因子与账户风控…",
          );
          timer = setTimeout(poll, 700);
        } else throw Error(r.error || r.status);
      } catch (e) {
        if (active) {
          readFailed.current = true;
          setError(e instanceof Error ? e.message : "读取研究失败");
          setBusy(false);
        }
      }
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [run, readAttempt]);
  async function submit(path: string, body: Item) {
    const bytes = new TextEncoder().encode(JSON.stringify([path, body]));
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
    const payload_hash = Array.from(digest, (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("");
    let saved;
    try {
      saved = JSON.parse(
        sessionStorage.getItem("pending_submit_key") || "null",
      );
    } catch {
      saved = null;
    }
    const key =
      saved?.payload_hash === payload_hash
        ? saved.client_request_id
        : crypto.randomUUID();
    sessionStorage.setItem(
      "pending_submit_key",
      JSON.stringify({
        client_request_id: key,
        payload_hash,
        created_at: Date.now(),
      }),
    );
    pending.current = { path, body };
    setInterrupted(false);
    const attempt = ++generation.current;
    setBusy(true);
    setError("");
    try {
      const result = await api(path, {
        ...body,
        ...(path === "/finance/quant/runs"
          ? { client_request_id: key }
          : { request_key: key }),
      });
      if (generation.current !== attempt) return;
      if (typeof result?.id !== "string" || !/^[0-9a-f]{32}$/.test(result.id))
        throw Error("未收到完整的研究编号，请重新同步。");
      for(const key of ["research-params","research-half-life","research-count","research-rebalance"])localStorage.removeItem(key);
      location.assign("/studio/runs/" + result.id+(training?"?playbook=announcement":""));
      pending.current = null;
      sessionStorage.removeItem("pending_submit_key");
    } catch (e) {
      if (generation.current === attempt) {
        setError(e instanceof Error ? e.message : "读取研究失败");
        setInterrupted(true);
        setBusy(false);
      }
    }
  }
  function launch(override?:Item) {
    const src=override||activeSource;
    const selected = accountOptions.find((a) => accountKey(a) === account);
    if (!selected) {
      setError("请选择研究账户及版本");
      return;
    }
    return submit("/finance/quant/runs", {
      ...execution,
      user_raw_prompt: rawPrompt,
      mounted_skill_ids:skillIds,
      workshop_selection:workshop?.selection,
      force_new: Boolean(report),
      factor_parameters: weighted ? {} : factorParams,
      half_life: halfLife,
      weights,
      limits: report?.study.settings.limits,
      factor,
      dataset_id: src?.ingest_id?null:dataset || null,
      source_type:src?.type||"frozen_bundle",event_ingest_id:src?.ingest_id,pool_id:src?.type==="pool"?dataset:null,
      tickers:[...(src?.ingest_id?src.symbols:universe)].sort(),
      account_id: selected.id,
      account_version: selected.version,
      top_n: count,
      rebalance,
      proposal: {
        action: side,
        quantity: qty,
        ticker,
        stop_price: side === "buy" ? stop : null,
      },
    });
  }
  function replay() {
    return submit("/runs/" + run + "/rerun", { title: "复算公告研究" });
  }
  const stages = report?.stages,
    study = report?.study,
    event = study?.bundle.event || sample?.event;
  const frozen = study?.account;
  const accountOptions =
    frozen && !accounts.some((a) => accountKey(a) === accountKey(frozen))
      ? [frozen, ...accounts]
      : accounts;
  function selectDataset(id: string) {
    generation.current++;
    pending.current = null;
    readFailed.current = false;
    if (!accounts.some((a) => accountKey(a) === account)) {
      const preferred =
        accounts.find((a) => a.id === "preset-balanced") || accounts[0];
      setAccount(preferred ? accountKey(preferred) : "");
    }
    setBusy(false);
    setError("");
    setDataset(id);
    setReport(undefined);
    setRun("");
    const url = new URL(location.href);
    url.searchParams.delete("quant_run");
    history.replaceState(null, "", url);
  }
  const weighted = Object.keys(weights).length > 0;
  const selectedSpec = sample?.catalog.factors.find(
    (f: Item) => f.id === factor,
  );
  const parameterLabels: Record<string, string> = {
    window: "计算窗口（交易日）",
    fast: "短窗口（交易日）",
    slow: "长窗口（交易日）",
    signal: "信号窗口（交易日）",
    width: "布林带标准差倍数",
  };
  const graph = stages?.["graph.trace_event"][date],
    risk = stages?.["risk.evaluate"];
  const sourceUrl = dataset
    ? "/api/v1/finance/quant/datasets/" + dataset + "/source"
    : "/api/v1/finance/quant/source";
  const datePicker = study && (
    <label>
      研究日期
      <select value={date} onChange={(e) => setDate(e.target.value)}>
        {study.bundle.calendar.map((d: string) => (
          <option key={d}>{d}</option>
        ))}
      </select>
    </label>
  );
  return (
    <section className="panel quant-research">
      {!run&&<ExecutionSettings value={execution} onChange={setExecution}/>}
      {report?.confidence_breakdown&&<Evidence data={report} trace={report.transparency}/>}
      {liveReport?.confidence_breakdown&&<Evidence data={liveReport} trace={liveReport.transparency}/>}
      {liveReport&&<article><small>{liveReport.event_label||"动态研究"} · 截至 {liveReport.as_of_time}</small><h2>{liveReport.active_research_source.title}</h2><p>{liveReport.event_summary}</p>{(liveReport.focus||liveReport.rows.slice(0,3)).map((r:Item)=><p key={r.symbol}><a href={"/studio/stocks/"+r.symbol}>{r.name} · {r.symbol}</a> {r.reason||"股票池研究标的"} {r.dimensions&&Object.entries({macro_chain_score:"上游",fundamental_pit_score:"基本面",price_volume_score:"量价",event_catalyst_score:"催化"}).map(([k,n])=>n+" "+(r.dimensions[k]??"样本不足")).join(" · ")}</p>)}{liveReport.evidence_items.map((n:Item)=><p key={n.url}><a href={n.url}>{n.title}</a> · {n.source}</p>)}<details><summary>量化验证详情</summary><Robustness run={run}/><p>{liveReport.account_name} · {liveReport.trade_days} 个共同交易日 · {liveReport.valid_dates} 个有效截面日</p>{liveReport.rows.map((r:Item)=><p key={r.symbol}>{r.name}　所选因子的截面值 {r.factor_value?.toFixed(3)??"样本不足"}</p>)}</details><a href="/studio/research">新建研究</a></article>}
      {run && !liveReport && (
        <div className="section-title">
          <h2>{event?.title || "公告量化研究"}</h2>
          {report && (
            <button onClick={() => setAudit(true)}>审计与复算详情</button>
          )}
        </div>
      )}
      {error && (
        <div role="alert">
          {error} <button onClick={()=>setError("")}>关闭提示</button>{" "}
          {(interrupted || readFailed.current) && (
            <button
              onClick={() => {
                if (interrupted && pending.current) {
                  void submit(pending.current.path, pending.current.body);
                  return;
                }
                setError("");
                setBusy(true);
                setReadAttempt((n) => n + 1);
              }}
            >
              重新同步状态
            </button>
          )}
          {(interrupted || readFailed.current) && (
            <button
              onClick={() => {
                setError("");
                setInterrupted(false);
                location.assign("/studio/research");
              }}
            >
              返回参数配置
            </button>
          )}
        </div>
      )}
      {!event && !error && !liveReport && (
        <p role="status">{run ? progress : "正在加载研究数据…"}</p>
      )}
      {!run && (
        <>
          {workshop&&<p className="notice">已带入因子 · {workshop.label} <button onClick={()=>setWorkshop(null)}>移除</button></p>}
          {training&&<p className="notice">已选平安银行年报、20 日动量与新闻过滤对照。运行后切换 3 月 14 日和 15 日，核对公告何时可用于收盘信号。</p>}
          <ResearchDatasets
            bind={setSource} launch={async s=>{await launch(s)}} fail={setError} clear={()=>setSource(undefined)} own={own}
            setOwn={setOwn}
            value={dataset}
            onChange={selectDataset}
          />
          <StrategyInput
            onConfirm={({
              spec,
              factor: template,
              factor_parameters,
              user_raw_prompt,
            }) => {
              setWorkshop(null);
              setRawPrompt(user_raw_prompt);
              setWeights({});
              setFactor(template || spec.factor);
              setFactorParams(factor_parameters || {});
              setCount(spec.count);
              setRebalance(spec.rebalance);
            }}
          />
          <div className="parameter-chips">
            <label>
              半衰期（自然日）
              <Hint text={explanations.decay} />
              <input
                type="number"
                min={1}
                max={365}
                value={halfLife}
                onChange={(e) => setHalfLife(Number(e.target.value))}
              />
            </label>
            <label>
              技术因子
              <select
                value={factor}
                disabled={weighted}
                onChange={(e) => {
                  setWorkshop(null);
                  setFactor(e.target.value);
                  setFactorParams({});
                }}
              >
                {sample?.catalog.factors
                  .filter(
                    (f: Item) =>
                      f.id.startsWith("tech.") &&
                      !f.id.startsWith("tech.custom."),
                  )
                  .map((f: Item) => (
                    <option key={f.id} value={f.id}>
                      {f.name}
                    </option>
                  ))}
              </select>
            </label>
            {!weighted &&
              Object.entries(selectedSpec?.parameters || {}).map(
                ([key, defaultValue]) => (
                  <label key={key}>
                    {parameterLabels[key] || key}
                    <input
                      type="number"
                      min={1}
                      max={252}
                      step={1}
                      value={factorParams[key] ?? Number(defaultValue)}
                      onChange={(e) =>
                        setFactorParams({
                          ...factorParams,
                          [key]: Number(e.target.value),
                        })
                      }
                    />
                  </label>
                ),
              )}
            <label>
              排名持股数
              <input
                type="number"
                min={1}
                max={universe.length}
                value={count}
                onChange={(e) => setCount(Number(e.target.value))}
              />
            </label>
            <label>
              调仓间隔（交易日）
              <input
                type="number"
                min={1}
                max={60}
                value={rebalance}
                onChange={(e) => setRebalance(Number(e.target.value))}
              />
            </label>
          </div>

          <details>
            <summary>自定义证券池 / 研究账户</summary>
            <div className="toolbar">
              <label>
                研究账户
                <select
                  value={account}
                  onChange={(e) => setAccount(e.target.value)}
                >
                  {accountOptions.map((a) => (
                    <option key={accountKey(a)} value={accountKey(a)}>
                      {a.account.name} · v{a.version}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={weighted}
                  onChange={(e) =>
                    setWeights(e.target.checked ? defaultWeights : {})
                  }
                />
                组合因子（截面排名加权）
                <small>
                  {Object.entries(weighted ? weights : defaultWeights)
                    .map(([id, w]) => id + " × " + w)
                    .join("，")}
                </small>
              </label>
              <fieldset>
                <legend>证券池</legend>
                {sample?.universe.map((t: string) => (
                  <label key={t}>
                    <input
                      type="checkbox"
                      checked={universe.includes(t)}
                      onChange={(e) =>
                        setUniverse((prev) =>
                          e.target.checked
                            ? [...prev, t]
                            : prev.filter((x) => x !== t),
                        )
                      }
                    />
                    {sample.names[t]} {t}
                  </label>
                ))}
              </fieldset>
            </div>
          </details>
          <ResearchSkills selected={skillIds} change={setSkills}/>
          {!activeSource?.ingest_id && activeSource?.type!=="pool" && universe.length < 3 && <p>请至少选择三只证券做横截面对照。</p>}
          <div className="notice">当前研究对象：{activeSource?.title||event?.title||"请选择数据源"}（{activeSource?.ingest_id?activeSource.symbols.length:universe.length} 只标的） <button onClick={()=>{setSource(undefined);setWorkshop(null);selectDataset("");document.querySelector(".datasets")?.scrollIntoView()}}>切换 / 清除</button></div>
          <button
            disabled={
              busy ||
              (own && !dataset) ||
              (!activeSource?.ingest_id && !universe.includes(ticker)) || !account ||
              !sample ||
              (!activeSource?.ingest_id && activeSource?.type!=="pool" && universe.length < 3) ||
              (!activeSource?.ingest_id && activeSource?.type!=="pool" && count > universe.length)
            }
            onClick={()=>launch()}
          >
            {busy ? "正在同步行情并创建研究…" : activeSource?.ingest_id||activeSource?.type==="pool"?"开始研究":"开始公告研究"}
          </button>
        </>
      )}
      {report && study && stages && (
        <>
          <a href={"/studio/sandbox?source_run_id=" + run}>
            在风控沙盒中试算下单 →
          </a>
          {audit && (
            <AuditDrawer
              report={report}
              run={run}
              onClose={() => setAudit(false)}
            />
          )}
          <nav className="toolbar tab-strip" aria-label="研究工作区">
            {tabs.map((t) => (
              <button
                key={t}
                aria-pressed={t === tab}
                onClick={() => setTab(t)}
              >
                {t}
              </button>
            ))}
          </nav>
          {tab === tabs[0] && (
            <>
              <p>
                {event.fact} {event.title} · 公开时间{" "}
                {disclosureTime(event.published_at)} · 首次可用{" "}
                {disclosureTime(event.available_at)}（北京时间）。
              </p>
              <p>仅支持具有可比前后期营业收入的披露。</p>
              <a
                href={
                  study?.settings.dataset_id || dataset
                    ? "/api/v1/finance/quant/datasets/" +
                      (study?.settings.dataset_id || dataset) +
                      "/source"
                    : "/api/v1/finance/quant/source"
                }
                target="_blank"
                rel="noreferrer"
              >
                核对公告原文
              </a>
              <h3>公告传导路径</h3>
              {datePicker}
              <p>{graph?.reason || "截至当日收盘可用的证据"}</p>
              {Date.parse(date + "T15:00:00+08:00") <
                Date.parse(event.available_at) && (
                <p className="notice">
                  已自动拦截未来函数。公告于{" "}
                  {disclosureTime(event.published_at)}{" "}
                  公开，所选收盘时点尚不可用，从 {initialDate(study.bundle)}{" "}
                  起计入研究。
                </p>
              )}
              {graph?.excluded_edges?.map((edge: Item) => (
                <p key={edge.relation + ":" + edge.version}>
                  关系 {edge.from} → {edge.to}（v{edge.version}） ·{" "}
                  {edge.reason}
                </p>
              ))}
              {graph?.paths.map((p: Item) => (
                <div key={p.edges.map((e: Item) => e.id).join("/")}>
                  <b>{study.bundle.markets[p.ticker]?.name || p.ticker}</b>
                  <p>
                    {p.edges
                      .map(
                        (e: Item) => e.basis + "（原文第 " + e.page + " 页）",
                      )
                      .join(" → ")}{" "}
                    · 暴露权重 {p.exposure}
                  </p>
                </div>
              ))}
              {graph?.paths.length > 0 && (
                <details>
                  <summary>复算当日新闻因子</summary>
                  <p>
                    营收变化 = {event.current_revenue} ÷{" "}
                    {event.previous_revenue} − 1 ={" "}
                    {fmt(graph.revenue_change, 6)}。以{" "}
                    {study.settings.half_life} 个自然日为半衰期。
                  </p>
                  {study.bundle.universe.map((id: string) => {
                    const row = graph.values[id];
                    return (
                      <p key={id}>
                        {study.bundle.markets[id].name}（{id}） ·{" "}
                        {row
                          ? fmt(graph.revenue_change, 6) +
                            " × 暴露 " +
                            fmt(row["news.entity_exposure"]) +
                            " × 衰减 " +
                            fmt(row["news.time_decay"], 6) +
                            " = " +
                            fmt(row["news.event_impact"], 6)
                          : "缺少当日可核对的暴露路径，因子值缺失。"}
                      </p>
                    );
                  })}
                </details>
              )}
            </>
          )}
          {tab === tabs[1] && <FactorChart report={report} />}
          {(tab===tabs[2]||tab===tabs[4])&&<p><a href={"/studio/sandbox?paper="+run}>一键转为纸面交易演练 →</a></p>}
          {tab === tabs[2] && (
            <>
              <h3>同因子策略对照</h3>
              <p>
                最终测试 {study.bundle.windows.test.join(" 至 ")} · 下期执行 ·
                每个组合独立起始资金{" "}
                {stages["strategy.backtest"].rank.initial_cash.toLocaleString()}{" "}
                元
              </p>
              {report.previously_exposed && (
                <p>这个测试区间已在本工作区查看过，调整后的对照属于复盘。</p>
              )}
              <Costs bt={stages["strategy.backtest"].rank}/>
              <StrategyChart results={stages["strategy.backtest"]} />
              <Robustness run={run}/>
              <StrategyComparison
                results={stages["strategy.backtest"]}
                graph={stages["graph.trace_event"]}
                bundle={study.bundle}
                sourceUrl={sourceUrl}
              />
            </>
          )}
          {tab === tabs[3] && (
            <>
              <h3>本次研究的三角色协作</h3>
              <div className="role-grid">
                {report.summary.roles.map((role: Item, i: number) => (
                  <article key={role.role}>
                    <small>规则引擎已核验</small>
                    <h3>{role.role}</h3>
                    <p>
                      {
                        [
                          event.fact,
                          "已按同一因子比较三种策略。",
                          risk.decision.reasons.join("。"),
                        ][i]
                      }
                    </p>
                    <p>
                      {
                        [
                          "首次可用 " + disclosureTime(event.available_at),
                          "因子有效观测 " +
                            report.summary.quality?.factor_valid +
                            " 条",
                          states[risk.decision.status] +
                            " · 许可 " +
                            risk.decision.quantity +
                            " 股",
                        ][i]
                      }
                    </p>
                    <a
                      href={sourceUrl + "#page=" + event.page}
                      target="_blank"
                      rel="noreferrer"
                    >
                      公告原文 第 {event.page} 页
                    </a>
                  </article>
                ))}
              </div>
            </>
          )}
          {tab === tabs[4] && (
            <>
              <h3>研究报告与复盘</h3>
              <p>
                {report.summary.summary} {report.summary.disclosure_scope}
              </p>
              {report.summary.quality && (
                <p>
                  行情覆盖 {report.summary.quality.actual_bars} /{" "}
                  {report.summary.quality.expected_bars} 条，因子有效{" "}
                  {report.summary.quality.factor_valid} 条，独立公告来源{" "}
                  {report.summary.quality.independent_sources} 个。验证期 5 日
                  Rank ICIR 为{" "}
                  {fmt(report.summary.quality.validation_rank_icir_5d)}
                  ，有效截面 {
                    report.summary.quality.validation_valid_dates
                  }{" "}
                  日。
                </p>
              )}
              <button disabled={busy} onClick={replay}>
                按冻结版本复算
              </button>
              <p>{study.bundle.limitations.join(" ")}</p>
              <p>
                报告指纹{" "}
                <button onClick={() => setAudit(true)}>
                  ✓ 已通过一致性校验 · 指纹{" "}
                  {report.summary.fingerprint.slice(0, 6)}…
                </button>
              </p>
              <a
                href={"/api/v1/finance/quant/runs/" + run + "/export"}
                download={"公告量化研究-" + run + ".json"}
              >
                导出完整研究报告与冻结数据
              </a>
              <p>
                <a
                  href={pageLink("账户与复盘", {
                    section: "研究复盘",
                    source_run_id: run,
                    account_id: study.account.id,
                    account_version: study.account.version,
                  })}
                >
                  记录观察结论与后续复盘
                </a>
              </p>
            </>
          )}
        </>
      )}
    </section>
  );
}
