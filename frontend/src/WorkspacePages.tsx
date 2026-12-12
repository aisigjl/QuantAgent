import {Knowledge,SkillSelect,Evidence,MemoryNotice} from "./ResearchContext";
import { Activity, ArrowDown, ArrowUp, Cable, LoaderCircle, Paperclip, RefreshCw, Save, ScanSearch, Sparkles, SquarePen, Trash2 } from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, Item, safeFetchJson } from "./api";
import { AlertSettings } from "./AlertBell";
import { DataMaintenance } from "./DataMaintenance";
import { HoverTip } from "./HoverTip";
import { MetricHelp } from "./MetricHelp";
import { SentimentBadge } from "./SentimentBadge";

function EventText({ item }: { item: Item }) {
  const title = String(item.title || "").trim();
  const heading = title.match(/^【[^】]+】/)?.[0] || title;
  const summary = String(item.summary || "").trim() || title;
  const body = summary.startsWith(heading) ? summary.slice(heading.length).trimStart() : summary;
  return (
    <>
      <h3>{heading}</h3>
      {body && <p>{body}</p>}
    </>
  );
}

export function Market() {
  const [o, O] = useState<Item>(),
    [rows, R] = useState<Item[]>([]),
    [selected, S] = useState(""),
    [report, A] = useState<Item>(),
    [pending, setPending] = useState(""),
    [err, E] = useState("");
  const busy = Boolean(pending);
  const item = rows.find((x) => x.id === selected) || rows[0],
    go = useNavigate();
  useEffect(() => {
    api("/market/overview")
      .then(O)
      .catch((e) => E(e.message));
  }, []);
  useEffect(() => {
    if (!rows.length)
      api("/market/flash-news")
        .then(R)
        .catch((e) => E(e.message));
  }, []);
  const activeEvent=useRef("");
  function pick(id: string) {
    activeEvent.current=id;
    S(id);
    A(undefined);
  }
  async function action(which: string) {
    setPending(which);
    E("");
    try {
      if (which === "event") {
        const ids = await api("/skills/mounted");
        const eventId=item.id;
        activeEvent.current=eventId;
        const result=await api("/market/flash-news/analyze", {
            id: item.id,
            skills: ids.enabled,
          });
        if(activeEvent.current===eventId)A(result);
      } else {
        O(await api("/market/" + which, {}));
        if (which === "refresh") {
          R(await api("/market/flash-news"));
          pick("");
        }
      }
    } catch (e) {
      E((e as Error).message);
    } finally {
      setPending("");
    }
  }
  return (
    <>
      <div className="section-title">
        <h1>市场总览</h1>
        <div className="toolbar">
          <small>
            {o?.cached_at?.replace("T", " ")}　
            {
              ({ fresh: "新鲜", stale: "已过期", missing: "缺少缓存" } as Item)[
                o?.status || ""
              ]
            }
          </small>
          <button aria-busy={pending === "refresh"} disabled={busy} onClick={() => action("refresh")}>
            <RefreshCw aria-hidden="true" />
            {pending === "refresh" ? "正在刷新…" : "刷新行情与快讯"}
          </button>
          <button
            className="primary"
            disabled={busy}
            onClick={() => action("analyze")}
          >
            <Sparkles aria-hidden="true" />
            {pending === "analyze" ? "正在研判…" : "AI 盘面研判"}
          </button>
        </div>
      </div>
      {err&&<p role="alert">{err}</p>}<div className="market-desk"><div>
      {o && <><p>{o.calendar_label}</p>
          <div className="index-strip">
            {["上证指数", "深证成指", "创业板指", "科创50"].map((n) => {
              const q = o.indices.find((r: Item) => r.name === n);
              return (
                <article key={n}>
                  <span className="index-name">{n}</span>
                  <strong>{q?.price ?? "—"}</strong>
                  <small className={q?.change_pct > 0 ? "gain" : q?.change_pct < 0 ? "loss" : ""}>
                    {q ? q.change_pct + "%" : "待刷新"}
                  </small>
                </article>
              );
            })}
          </div>
          <section>
            <div className="section-title">
              <div className="toolbar">
                {["早盘前瞻", "盘中快评", "收盘复盘"].map((t, i) => {
                  const s = ["pre_market", "intraday", "post_market"][i];
                  return (
                    <button
                      key={t}
                      aria-pressed={o.session === s}
                      onClick={() =>
                        api("/market/overview?session=" + s).then(O)
                      }
                    >
                      {t}
                    </button>
                  );
                })}
              </div>
              <small>
                {o.breadth.scope}　上涨 {o.breadth.up} · 下跌 {o.breadth.down} ·
                平盘 {o.breadth.flat}
              </small>
            </div>
            <p>{o.brief}</p>
          </section>
          <div className="cols">
            <section>
              <h2>热门个股</h2>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>代码</th>
                      <th>现价</th>
                      <th>涨跌幅</th>
                    </tr>
                  </thead>
                  <tbody>
                    {o.hot_stocks.map((r: Item) => (
                      <tr
                        key={r.code}
                        onClick={() => go("/stock/" + r.code.slice(-6), { state: { stockName: r.name } })}
                      >
                        <td>
                          <Link to={"/stock/" + r.code.slice(-6)} state={{ stockName: r.name }} onClick={e => e.stopPropagation()}>
                            {r.name}
                          </Link>
                        </td>
                        <td>{r.code}</td>
                        <td>{r.price}</td>
                        <td className={r.change_pct > 0 ? "gain" : r.change_pct < 0 ? "loss" : ""}>
                          {r.change_pct}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section>
              <h2>盘面总览与风险警示</h2>
              <p>{o.analysis.market_summary}</p>
              <p>{o.analysis.index_commentary}</p>
              {o.analysis.risk_warnings?.map((v: string) => (
                <p key={v}>{v}</p>
              ))}
            </section>
          </div>
        </>
      }
      </div><div>
        <div className="three">
          <section>
            <h2>市场快讯</h2>
            <div className="scroll flash-list">
              {rows.map((r) => (
                <button
                  className="flash"
                  aria-pressed={r.id === item?.id}
                  key={r.id}
                  onClick={() => pick(r.id)}
                >
                  <span className="flash-meta">
                    <small>{r.source} · {r.time}</small>
                    <SentimentBadge item={r} />
                  </span>
                  <span className="flash-summary">{r.title || r.summary}</span>
                </button>
              ))}
            </div>
          </section>
          <section>
            <h2>事件地图</h2>
            <div className="map">
              {Object.entries({
                macro: ["宏观与政策", "#936020"],
                industry: ["行业与公司", "#A65B3F"],
                flow: ["市场与资金", "#28694f"],
                overseas: ["海外与大宗", "#4B6B8A"],
              }).map(([theme, [name, color]]) => (
                <div className="quadrant" key={theme}>
                  <small>{name}</small>
                  <div>
                    {!rows.some(r=>r.theme===theme)&&<small>本期未收录相关快讯</small>}
                    {rows.map(
                      (r, i) =>
                        r.theme === theme && (
                          <HoverTip as="button"
                            key={r.id}
                            tip={r.title}
                            aria-pressed={item?.id === r.id}
                            style={{ backgroundColor: color }}
                            onClick={() => pick(r.id)}
                          >
                            {i + 1}
                          </HoverTip>
                        ),
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
          <section>
            <h2>事件研判</h2>
            {item ? (
              <>
                <EventText item={item} />
                <p>
                  <a href={item.url} target="_blank" rel="noreferrer">
                    {item.source}原文
                  </a>
                </p>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => action("event")}
                >
                  <ScanSearch aria-hidden="true" />
                  {pending === "event" ? "正在研判事件…" : "AI 研判该事件"}
                </button>
                {report && (
                  <>
                    <Evidence data={report}/><h3>核心结论</h3><p>
                      {report.report} {report.refs.join(" · ")}
                    </p>
                    {report.article&&<><h3>正文关键数据</h3><small>{report.article.fetch_status==="full_article"?"已读取全文":"抓取受限 · 使用快讯摘要"} · {report.article.char_count} 字 · {report.article.table_rows_count} 行表格</small>
                      {report.article.tables.map((t:Item,i:number)=><div className="answer-table" key={i}><table><tbody>{t.rows.map((row:string[],j:number)=><tr key={j}>{row.map((v,k)=><td key={k}>{v}</td>)}</tr>)}</tbody></table></div>)}
                      <h3>三维情感因子</h3>{[["polarity","文本极性"],["intensity","事件强度"],["confirmation","市场验证"]].map(([k,n])=><p key={k}>{n}　<meter min={k==="intensity"?0:-1} max={1} value={report.sentiment[k]??0}/>　{report.sentiment[k]?.toFixed(2)??"待核验"}</p>)}<p>事件 Alpha {report.sentiment.event_alpha??"—"} · {report.sentiment.signal}</p>
                      <h3>正文关联个股</h3>{report.stocks.map((r:Item)=><article key={r.symbol}><Link to={"/stock/"+r.symbol}>{r.name} {r.symbol} →</Link><p>{r.institutions!=null&&r.institutions+" 家机构 · "}现价 {r.price??"—"} · 今日 {r.change_pct?.toFixed(2)??"—"}% · 近 5 日 {r.change_5d_pct?.toFixed(2)??"—"}%</p><small>{r.evidence}</small></article>)}</>}
                    {Object.entries(report.related).map(([k, n]) => (
                      <Link key={k} to={"/stock/" + k} state={{ stockName: String(n) }}>
                        {String(n)} {k}　
                      </Link>
                    ))}
                  </>
                )}
              </>
            ) : (
              <p>正在获取公开快讯…</p>
            )}
          </section>
        </div></div></div>
    </>
  );
}

export function Chat() {
  const [skills,setSkills]=useState<string[]>([]),[evidence,setEvidence]=useState<Item>(),[attachedFactors,setFactors]=useState<string[]>([useLocation().state?.factor].filter(Boolean)),[stockQuery,stockSearch]=useState(""),[matches,setMatches]=useState<Item[]>([]);
  const [menu,Menu]=useState(""),[docs,Docs]=useState<Item[]>([]),[catalog,Catalog]=useState<Item[]>([]),[models,Models]=useState<Item[]>([]);
  useEffect(()=>{api("/settings/models").then(Models).catch(e=>M(e.message));api("/finance/factors/catalog").then(Catalog).catch(e=>M(e.message))},[]);
  useEffect(()=>{let live=true;const t=setTimeout(()=>{if(stockQuery)api("/finance/securities/search?q="+encodeURIComponent(stockQuery)).then(r=>live&&setMatches(r));else setMatches([])},200);return()=>{live=false;clearTimeout(t)}},[stockQuery]);

  const loc = useLocation(),
    [chip, C] = useState<Item | undefined>(loc.state?.stock),
    [rows, R] = useState<Item[]>([]),
    [id, I] = useState(""),
    [loading, setLoading] = useState(true),
    [text, T] = useState(""),
    [trace, H] = useState<string[]>([]),
    [busy, B] = useState(false),
    [msg, M] = useState(""),
    [draft, D] = useState<Item[]>([]);
  const current = rows.find((r) => r.id === id);
  useEffect(()=>{setEvidence(undefined)},[id]);
  const title = current?.title || "新对话";
  const firstQuestion = current?.messages?.[0]?.content ?? draft[0]?.content;
  const showTitle = !firstQuestion || (title !== "新对话" && title !== firstQuestion &&
    !(title.endsWith("...") && firstQuestion.trim().replaceAll("\n", " ").startsWith(title.slice(0, -3))));
  const viewport = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);

  // Follow the message pane only. The reader can pause by scrolling up, even mid-stream.
  useLayoutEffect(() => {
    const pane = viewport.current;
    if (following && pane) pane.scrollTop = pane.scrollHeight;
  }, [current, draft, following]);
  useLayoutEffect(() => {
    const pane = viewport.current;
    if (!pane || !following) return;
    const observer = new ResizeObserver(() => { pane.scrollTop = pane.scrollHeight; });
    observer.observe(pane);
    return () => observer.disconnect();
  }, [following]);

  async function load(create = false) {
    setLoading(true);
    try {
      const wanted = create ? (await api("/chat/sessions", {})).id : undefined;
      const data = await api("/chat/sessions");
      setFollowing(true);
      D([]);
      H([]);
      M("");
      R(data);
      I(wanted || data[0]?.id || "");
    } catch (e) {
      M((e as Error).message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => {
    void load();
  }, []);
  async function send() {
    if (!text.trim() || busy || loading) return;
    setFollowing(true);
    B(true);
    H([]);
    M("");
    const question = { role: "user", content: text };
    // A tool call resets the answer buffer, but keep any visible introduction
    // in place as progress until the next response is ready to render.
    const waiting = (label: string) => D((previous) => [
      question,
      { role: "assistant", pending: label, content: previous[0] === question ? previous[1]?.content : undefined },
    ]);
    waiting("正在分析…");
    let answer = "";
    let done = false;
    let previewTimer: number | undefined;
    let streaming = false;
    function publish() {
      window.clearTimeout(previewTimer);
      previewTimer = undefined;
      streaming = true;
      D([question, { role: "assistant", content: answer }]);
    }
    let sid = id;
    try {
      if (!sid) {
        const session = await api("/chat/sessions", {});
        sid = session.id;
        I(sid);
        R([session]);
      }
      const resp = await fetch("/api/v1/chat/sessions/" + sid + "/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content: text, skills, documents:docs.map(d=>d.id), factors:attachedFactors,
          attached_context: chip
            ? { type: "stock_fact_pack", symbol: chip.symbol }
            : undefined,
        }),
      });
      if (!resp.ok || !resp.body) throw Error("对话请求失败");
      const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += chunk.value;
        let pos;
        while ((pos = buf.indexOf("\n\n")) >= 0) {
          const event = JSON.parse(buf.slice(0, pos).slice(6));
          buf = buf.slice(pos + 2);
          if(event.type==="research_evidence")setEvidence(event);
          if (event.type.startsWith("tool_")) {
            H((old) => [...old, event.text]);
            if (!answer) waiting(event.type === "tool_call" ? "正在查询资料…" : "正在分析…");
          }
          if (event.type === "error") throw Error(event.text);
          if (event.type === "done") done = true;
          if (event.type === "assistant_delta" || event.type === "assistant_replace") {
            answer = event.type === "assistant_replace" ? event.text : answer + event.text;
            if (!answer) {
              window.clearTimeout(previewTimer);
              previewTimer = undefined;
              streaming = false;
              waiting("正在分析…");
            } else if (streaming || answer.length >= 48 || event.type === "assistant_replace") {
              publish();
            } else {
              // A tool call can retract a short preamble. Only hold the opening fragment.
              previewTimer ??= window.setTimeout(publish, 500);
            }
          }
        }
      }
      if (!done || !answer.trim()) throw Error("回答中断，请重新发送。");
      publish();
      T("");
      const data: Item[] = await api("/chat/sessions");
      const saved = data.find((row) => row.id === sid)?.messages;
      if (saved?.at(-2)?.content !== text || saved?.at(-1)?.content !== answer) {
        throw Error("回答已显示，但未能确认会话已保存。");
      }
      R(data);
      D([]);
    } catch (e) {
      if (!done || !answer.trim()) D([question]);
      M((e as Error).message);
    } finally {
      window.clearTimeout(previewTimer);
      B(false);
    }
  }
  return (
    <>
      <h1>研究对话</h1><MemoryNotice symbol={chip?.symbol}/>
      <div className="chatgrid">
        <section>
          <h2>历史会话</h2>
          <button
            disabled={busy || loading}
            onClick={() => load(true)}
          >
            <SquarePen aria-hidden="true" />
            新建对话
          </button>
          <div className="stack">
            {["自由研究对话","多智能体研判归档"].map((group,i)=><div key={group}><h3>{group}</h3>{rows.filter(r=>r.title.startsWith("研判归档 · ")===Boolean(i)).map((r) => (
              <button
                key={r.id}
                disabled={busy || loading}
                aria-pressed={r.id === id}
                onClick={() => {
                  if (r.id === id) return;
                  setFollowing(true);
                  D([]);
                  I(r.id);
                  const code=r.title.startsWith("研判归档 · ")&&r.title.split(" ").at(-1);
                  if(code)C({symbol:code,name:r.title.split(" ").slice(2,-1).join(" ")});
                  H([]);
                  M("");
                }}
              >
                {r.title === "新对话"
                  ? "新对话 · " +
                    (r.created_at || r.updated_at || r.id)
                      .replace("T", " ")
                      .slice(5, 19)
                  : r.title}
              </button>
            ))}</div>)}
          </div>
          {id && (
            <button className="danger"
              disabled={busy || loading}
              onClick={async () => {
                if (confirm("删除当前会话？")) {
                  await api("/chat/sessions/" + id, undefined, "DELETE");
                  load();
                }
              }}
            >
              <Trash2 aria-hidden="true" />
              删除当前会话
            </button>
          )}
        </section>
        <section aria-label={title}>
          {showTitle && <h2>{title}</h2>}
          <div className="chat-thread">
            <div className="messages" ref={viewport} role="log" aria-label="对话消息" tabIndex={0}
              onScroll={({ currentTarget: pane }) => {
                setFollowing(pane.scrollHeight - pane.scrollTop - pane.clientHeight <= 4);
              }}>
              {[...(current?.messages || []), ...draft].map((m, i) => (
                <article key={i} data-role={m.role} aria-label={m.role === "user" ? "你" : "QuantAgent"}>
                  {m.role !== "user" && <small className="chat-author">
                    <Activity aria-hidden="true" />QuantAgent
                    {m.pending && m.content && <span role="status">{m.pending}</span>}
                  </small>}
                  {m.pending && !m.content ? <small role="status">{m.pending}</small> : <div className="markdown">
                    <Markdown
                      remarkPlugins={[remarkGfm]}
                      components={{
                        table: ({children}) => (
                          <div className="answer-table" role="region" aria-label="分析数据表" tabIndex={0}>
                            <table>{children}</table>
                          </div>
                        ),
                      }}
                      allowedElements={[
                        "table", "thead", "tbody", "tr", "th", "td", "del",
                        "p",
                        "strong",
                        "em",
                        "ol",
                        "ul",
                        "li",
                        "br",
                        "code",
                        "pre",
                        "blockquote",
                        "h1",
                        "h2",
                        "h3",
                      ]}
                      unwrapDisallowed
                    >
                      {m.content}
                    </Markdown>
                  </div>}
                  {m.research&&i!==(current?.messages?.length||0)-1&&<Evidence data={m.research}/>}
                </article>
              ))}
            </div>
            {!following && <button type="button" className="chat-latest" onClick={() => setFollowing(true)}>
              <ArrowDown aria-hidden="true" />回到最新
            </button>}
          </div>
          <div className="toolbar">{chip&&<button onClick={()=>C(undefined)}>{chip.name} {chip.symbol} ×</button>}{skills.map(n=><button key={n} onClick={()=>setSkills(skills.filter(s=>s!==n))}>{n} ×</button>)}{attachedFactors.map(f=><button key={f} onClick={()=>setFactors(attachedFactors.filter(v=>v!==f))}>{f} ×</button>)}{docs.map((d,i)=><button key={d.id} onClick={()=>Docs(docs.filter(x=>x.id!==d.id))}>{d.filename} [K{i+1}] ×</button>)}</div>
          <div className="chat-composer">
            <textarea
              aria-label="研究问题"
              placeholder="输入你的研究问题"
              rows={2}
              value={busy ? "" : text}
              readOnly={busy}
              onChange={(e) => T(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  if (!e.repeat) void send();
                }
              }}
            />
            <div className="composer-tools"><button aria-label="添加研究上下文" aria-expanded={!!menu} onClick={()=>Menu(menu?"":"选择")}>＋</button>
            {menu&&<section className="composer-menu"><div className="toolbar">{["上传资料","大师视角","关联股票","量化因子"].map(v=><button key={v} aria-pressed={menu===v} onClick={()=>Menu(v)}>{v}</button>)}</div>
              {menu==="上传资料"&&<Knowledge onUpload={d=>{Docs(prev=>[...prev.filter(r=>r.id!==d.id),d].slice(-8));Menu("")}}/>}
              {menu==="大师视角"&&<SkillSelect value={skills} onChange={setSkills}/>}
              {menu==="关联股票"&&<><input placeholder="输入股票名称或代码" value={stockQuery} onChange={e=>stockSearch(e.target.value)}/>{matches.map(m=><button key={m.symbol} onClick={()=>{C(m);stockSearch("");Menu("")}}>{m.name} {m.symbol}</button>)}</>}
              {menu==="量化因子"&&<select aria-label="挂载因子" value="" onChange={e=>{setFactors([...new Set([...attachedFactors,e.target.value])].slice(-12));Menu("")}}><option value="">选择因子</option>{catalog.map(f=><option key={f.factor_id} value={f.name+" · "+(f.formula_dsl||f.dsl_expression||f.factor_id)}>{f.name}</option>)}</select>}
            </section>}
            <select aria-label="当前模型" value={models.find(m=>m.active)?.id||""} onChange={async e=>{try{Models(await api("/settings/models/"+e.target.value,{}))}catch(err){M((err as Error).message)}}}>{models.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select>
            <HoverTip as="button"
              className="primary"
              aria-label={busy ? "正在生成回答" : "发送"}
              tip={busy ? "正在生成回答" : "发送（Ctrl / ⌘ + Enter）"}
              disabled={busy || loading || !text.trim()}
              onClick={send}
            >
              {busy ? <LoaderCircle className="chat-wait" aria-hidden="true" /> : <ArrowUp aria-hidden="true" />}
            </HoverTip></div>
          </div>
          {msg && (
            <p role="alert">
              {msg}{" "}
              {/模型|LLM/i.test(msg) && (
                <Link to="/settings">去配置模型 →</Link>
              )}
            </p>
          )}
        </section>
        <section>
          <h2>分析过程</h2>
          <Evidence data={evidence||current?.messages?.at(-1)?.research}/>
          {trace.map((v, i) => (
            <p key={i}>{v}</p>
          ))}
        </section>
      </div>
    </>
  );
}

const skillLabels: Record<string, { name: string; description: string }> = {
  "source-pages": {
    name: "定位公告原文",
    description: "标出引用内容来自哪份公告、哪一页，方便回到原文核对。",
  },
  "event-paths": {
    name: "分析事件影响",
    description: "沿着已有证据，梳理一条消息可能影响哪些行业和公司。",
  },
  "time-boundary": {
    name: "检查回测数据时点",
    description: "检查回测有没有提前用到当时尚未公布的数据，例如下个月才发布的财报。",
  },
  "risk-budget": {
    name: "核对账户风险预算",
    description: "核对可用现金、单笔风险和单只股票的仓位是否超出预算。",
  },
};


export function Settings() {
  const [cfg, C] = useState<Item>(),
    [skills, S] = useState<Item>(),
    [catalog, L] = useState<Item[]>([]),
    [msg, M] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    Promise.all([
      api("/settings/llm"),
      api("/skills/mounted"),
      api("/finance/skills"),
    ])
      .then(([c, s, l]) => {
        C({ ...c, llm_api_key: "" });
        S(s);
        L(Array.isArray(l) ? l : l.items || []);
      })
      .catch((e) => M(e.message));
  }, []);
  async function act(fn: () => Promise<unknown>, label: string) {
    B(true);
    try {
      await fn();
      M(label);
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  async function upload(f?: File) {
    if (!f) return;
    const data = new FormData();
    data.append("file", f);
    await act(
      async () =>
        S(
          await safeFetchJson("/api/v1/skills/upload", {
            method: "POST",
            body: data,
          }),
        ),
      "技能已上传",
    );
  }
  return (
    <>
      <h1>技能与模型配置</h1><Knowledge manage/>
      {msg && <p role="status">{msg}</p>}
      <div className="cols settings-columns">
        <section className="forms">
          <h2>模型配置</h2>
          {cfg && (
            <>
              <div className="toolbar">
                {[
                  [
                    "ModelArts（华为云）",
                    "https://api.modelarts-maas.com/openai/v1",
                    "deepseek-v3",
                  ],
                  [
                    "阿里云",
                    "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
                    "deepseek-v4.1-flash-1017",
                  ],
                  ["DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"],
                ].map(([t, u, m]) => (
                  <button
                    key={t}
                    aria-pressed={cfg.llm_base_url === u && cfg.llm_model === m}
                    onClick={() =>
                      C({
                        ...cfg,
                        llm_base_url: u,
                        llm_model: m,
                        llm_api_key: "",
                      })
                    }
                  >
                    {t}
                  </button>
                ))}
              </div>
              {[
                ["llm_base_url", "Base URL"],
                ["llm_model", "模型名称"],
                ["llm_api_key", "API Key"],
                ["max_react_steps", "最大推理步数"],
                ["temperature", "Temperature"],
              ].map(([k, t], i) => (
                <label key={k}>
                  {t}
                  <input
                    type={i === 2 ? "password" : i >= 3 ? "number" : "text"}
                    step={i === 4 ? ".05" : "1"}
                    value={cfg[k]}
                    placeholder={
                      i === 2 && cfg.configured ? "已保存，留空沿用" : ""
                    }
                    onChange={(e) =>
                      C({
                        ...cfg,
                        [k]: i >= 3 ? Number(e.target.value) : e.target.value,
                      })
                    }
                  />
                </label>
              ))}
              <div className="toolbar">
                <button
                  disabled={busy}
                  onClick={() =>
                    act(() => api("/settings/llm/test", cfg), "模型连接成功")
                  }
                >
                  <Cable aria-hidden="true" />
                  测试连接
                </button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    act(
                      async () =>
                        C({
                          ...(await api("/settings/llm", cfg, "PUT")),
                          llm_api_key: "",
                        }),
                      "全站配置已保存",
                    )
                  }
                >
                  <Save aria-hidden="true" />
                  保存配置
                </button>
              </div>
            </>
          )}
        </section>
        <section>
          <h2>技能中心</h2>
          {skills?.options.map((v: string) => (
            <label key={v} style={{ display: "block" }}>
              <input
                type="checkbox"
                checked={skills.enabled.includes(v)}
                onChange={(e) =>
                  act(
                    async () =>
                      S(
                        await api(
                          "/skills/mounted",
                          e.target.checked
                            ? [...skills.enabled, v]
                            : skills.enabled.filter((x: string) => x !== v),
                          "PUT",
                        ),
                      ),
                    "技能开关已保存",
                  )
                }
              />
              {v}
            </label>
          ))}
          <label
            className="skill-drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              upload(e.dataTransfer.files[0]);
            }}
          >
            上传或拖入 SKILL.md
            <input
              type="file"
              accept=".md"
              onChange={(e) => upload(e.target.files?.[0])}
            />
          </label>
          <h3 className="skill-rules-title">内置分析与风控规则</h3>
          <ul className="skill-rules">
            {catalog.map((skill) => {
              const label = skill.source === "builtin" ? skillLabels[skill.slug] : undefined;
              const name = label?.name ?? skill.name;
              return (
                <li key={skill.id}>
                  <strong>
                    {name}
                    <MetricHelp name={name} description={label?.description || skill.description || "暂无说明"} />
                  </strong>
                  <span className={skill.locked || skill.enabled ? "pill" : undefined}>
                    {skill.locked ? "固定启用" : skill.enabled ? "已启用" : "未启用"}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
      <section className="maintenance-panel">
        <h2>通知与数据维护</h2>
        <AlertSettings />
        <DataMaintenance />
      </section>
    </>
  );
}
