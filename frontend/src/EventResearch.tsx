import { useEffect, useState } from "react";
import { api, type Item } from "./api";
import { freshness } from "./MarketDesk";
function displayTime(s:string){return s?new Date(s).toLocaleString("sv-SE",{timeZone:"Asia/Shanghai"}).slice(0,16):"发布时间未核验"}
const root = "/finance/events/";
export function EventResearch({ mode, bind, launch, fail }: { mode: string,bind:(s:Item)=>void,launch:(s:Item)=>Promise<void>,fail:(s:string)=>void }) {
  const [input, setInput] = useState(""),
    [event, setEvent] = useState<Item>(),
    [draft, setDraft] = useState<Item>(),
    [selected, setSelected] = useState<string[]>([]),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(() => {
    const id = new URLSearchParams(location.search).get("event");
    if (id)
      api(root + encodeURIComponent(id) + "/to-research-draft", {})
        .then(d=>{setDraft(d);bind(source(d))})
        .catch((e) => setError(e.message));
  }, []);
  function source(d:Item){return {type:d.source_type,ingest_id:d.ingest_id,title:d.title,symbols:d.symbols}}
  const article = mode === "url";
  async function submit(toDraft = false) {
    setBusy(true);
    setError("");
    try {
      if (toDraft) {
        const d=await api(root+event!.id+"/to-research-draft",{urls:selected});
        setDraft(d);bind(source(d));await launch(source(d));
        return;
      }
      setDraft(undefined);
      setEvent(undefined);
      const r = await api(
        root + (article ? "ingest-url" : "search-news"),
        article ? { url: input } : { query: input },
      );
      setEvent(r);bind({type:r.source_type,ingest_id:r.id,title:r.title,symbols:r.related_symbols});
      setSelected(r.evidence_items.map((n: Item) => n.url));
    } catch (e) {
      fail((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <label>
        {article ? "文章链接" : "新闻关键词或问题"}
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={article ? "https://…" : "如：降准 银行股"}
        />
      </label>
      <button disabled={busy || !input.trim()} onClick={() => submit()}>
        {busy ? "处理中…" : article ? "抓取并解析" : "检索新闻"}
      </button>
      {error && <p role="alert">{error}</p>}
      {event && !draft && (
        <article className="impact">
          <small>
            {freshness[event.data_freshness]} ·{" "}
            {event.published_at_verified
              ? "发布时间已核验 · " + displayTime(event.published_at)
              : "发布时间未核验"}
          </small>
          <h3>{event.title}</h3>
          <p>{event.summary}</p>
          {event.related_symbols.map((s: string) => (
            <span className="pill" key={s}>
              {event.symbol_names?.[s]} {s}
            </span>
          ))}
          <div className="evidence-list">
            {event.evidence_items.map((n: Item) => (
              <label key={n.url}>
                <input
                  type="checkbox"
                  checked={selected.includes(n.url)}
                  onChange={(e) =>
                    setSelected(
                      e.target.checked
                        ? [...selected, n.url]
                        : selected.filter((s) => s !== n.url),
                    )
                  }
                />
                <span>
                  <a href={n.url} target="_blank" rel="noreferrer">
                    {n.title}
                  </a>
                  <small>
                    {n.source} · {displayTime(n.published_at)}
                  </small>
                </span>
              </label>
            ))}
          </div>
          <button
            disabled={!selected.length || busy}
            onClick={() => submit(true)}
          >
            {busy?"正在同步关联股行情并创建研究…":"一键发起研究"}
          </button>
        </article>
      )}
      {draft && (
        <article className="impact">
          <small>
            事件研究草稿 ·{" "}
            {
              (
                {
                  positive: "偏正面",
                  negative: "偏负面",
                  neutral: "中性",
                } as Record<string, string>
              )[draft.sentiment]
            }
          </small>
          <h3>{draft.title}</h3>
          <p>{draft.summary}</p>
          <div>
            {draft.symbols.map((s: string) => (
              <span key={s} className="pill">
                {s}
              </span>
            ))}
          </div>
          <h4>引用证据</h4>
          {draft.evidence_items.map((n: Item) => (
            <p key={n.url}>
              <a href={n.url} target="_blank" rel="noreferrer">
                {n.title}
              </a>{" "}
              · {n.source} · {displayTime(n.published_at)}
            </p>
          ))}
        </article>
      )}
    </div>
  );
}
