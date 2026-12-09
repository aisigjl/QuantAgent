import {StockDecision} from "./StockDecision";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
const root = "/finance/";
export const freshness: Record<string, string> = {
  live: "最新获取",
  cached: "本地缓存",
  fallback: "离线降级",
};
const stamp = (s?: string) =>
  s
    ? new Date(s).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "时间待核验";
const scenes: Record<string, string> = {
  pre_market: "早盘前瞻",
  intraday: "盘中快评",
  post_market: "收盘复盘",
};

export function MarketDesk() {
  const [overview, setOverview] = useState<Item>({}),
    [brief, setBrief] = useState<Item>(),
    [feed, setFeed] = useState<Item>(),
    [scene, setScene] = useState("pre_market"),
    [filter, setFilter] = useState("全部快讯"),
    [busy, setBusy] = useState(""),
    [error, setError] = useState("");
  useEffect(() => {
    Promise.all([
      api(root + "market/overview").then(setOverview),
      api(root + "briefings/latest").then(setBrief),
      api(root + "events/flashes?refresh=false").then(setFeed),
    ]).catch((e) => setError(e.message));
  }, []);
  async function act(label: string, fn: () => Promise<void>) {
    setBusy(label);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy("");
    }
  }
  return (
    <>
      {error && <p role="alert">{error}</p>}
      <section className="panel">
        <div className="section-title">
          <h2>全球市场指数</h2>
          <button
            disabled={!!busy}
            onClick={() =>
              act("quote", async () =>
                setOverview(await api(root + "market/refresh-overview", {})),
              )
            }
          >
            {busy === "quote" ? "刷新中…" : "刷新行情"}
          </button>
        </div>
        {[
          ["A 股大盘", "CN_INDEX"],
          ["隔夜美股与中概", "US_INDEX", "HK_CN_ADR"],
        ].map(([title, ...keys]) => (
          <div key={title}>
            <h3>{title}</h3>
            <div className="quote-grid">
              {keys
                .flatMap((k) => overview[k]?.items || [])
                .map((r: Item) => (
                  <article key={r.code}>
                    <small>{r.name}</small>
                    <strong>
                      {r.latest_value?.toLocaleString("zh-CN", {
                        maximumFractionDigits: 2,
                      }) ?? "—"}
                    </strong>
                    <span className={r.change_pct>0?"gain":r.change_pct<0?"loss":""}>
                      {r.change_pct == null
                        ? "待更新"
                        : (r.change_pct >= 0 ? "+" : "") + r.change_pct + "%"}
                    </span>
                    <small>
                      {freshness[r.data_freshness]} · {stamp(r.as_of_time)}
                    </small>
                  </article>
                ))}
            </div>
          </div>
        ))}
      </section>
      <section className="panel">
        <h2>今日宏观与自选分析简报</h2>
        <div className="toolbar">
          {Object.entries(scenes).map(([key, name]) => (
            <button
              key={key}
              aria-pressed={scene === key}
              onClick={() => setScene(key)}
            >
              {name}
            </button>
          ))}
          <button
            disabled={!!busy}
            onClick={() =>
              act("brief", async () => {
                setBrief(
                  await api(root + "briefings/generate", {
                    scene,
                    refresh_market: true,
                  }),
                );
                setOverview(await api(root + "market/overview"));
                setFeed(await api(root + "events/flashes?refresh=false"));
              })
            }
          >
            {busy === "brief" ? "生成中…" : "生成当前行情分析"}
          </button>
        </div>
        {brief && (
          <>
            <small>
              {scenes[brief.scene]} · {stamp(brief.as_of_time)} ·{" "}
              {freshness[brief.data_freshness]}
            </small>
            <h3>{brief.headline}</h3>
            <div className="pillar-grid">
              {brief.macro_pillars.map((p: Item) => (
                <article key={p.pillar}>
                  <small>{p.pillar}</small>
                  <strong className={p.status==="上涨"?"gain":p.status==="下跌"?"loss":""}>{p.status}</strong>
                  <p>{p.summary}</p>
                  {p.news_links?.map((n: Item) => (
                    <a
                      href={n.url}
                      target="_blank"
                      rel="noreferrer"
                      key={n.url}
                    >
                      {n.title} · {stamp(n.published_at)}
                    </a>
                  ))}
                </article>
              ))}
            </div>
            <h3>与我的持仓/自选相关</h3>
            {!brief.watchlist_impacts.length && (
              <a href="/studio/watchlist">添加持仓或自选股</a>
            )}
            {brief.watchlist_impacts.map((r: Item) => (
              <article className="impact" key={r.symbol}>
                <b>
                  {r.name}　{r.symbol}
                </b>
                　<span className="pill">{r.signal_level}</span>
                <small>
                  {r.relation} · {r.industry || "行业待分类"}
                </small>
                <p>{r.reason}</p>
                <div className="action-links"><StockDecision symbol={r.symbol}/><a href={"/studio/research?ticker=" + r.symbol}>去研究</a>　
                <a href={r.action_route}>风控试算</a></div>
              </article>
            ))}
            <h3>观察清单</h3>
            <ul>
              {brief.risk_and_observation_checklist.map((v: string) => (
                <li key={v}>{v}</li>
              ))}
            </ul>
            <small>{brief.disclaimer}</small>
          </>
        )}
      </section>
      <section className="panel">
        <div className="section-title">
          <h2>实时快讯</h2>
          <button
            disabled={!!busy}
            onClick={() =>
              act("feed", async () =>
                setFeed(await api(root + "events/flashes")),
              )
            }
          >
            刷新快讯
          </button>
        </div>
        <div className="toolbar">
          {["全部快讯", "国家政策", "命中我的持仓与自选"].map((f) => (
            <button
              key={f}
              aria-pressed={f === filter}
              onClick={() => setFilter(f)}
            >
              {f}
            </button>
          ))}
        </div>
        <small>
          {freshness[feed?.data_freshness]} · {stamp(feed?.as_of_time)}
        </small>
        {feed?.items
          .filter(
            (r: Item) =>
              filter === "全部快讯" ||
              (filter === "国家政策" ? r.policy : r.mine),
          )
          .map((r: Item) => (
            <article className="flash-row" key={r.url}>
              <a href={r.url} target="_blank" rel="noreferrer">
                {r.title}
              </a>
              <small>
                {r.source} · {stamp(r.published_at)}
              </small>
              <button
                disabled={!!busy}
                onClick={() =>
                  act("flash", async () => {
                    const e = await api(root + "events/flash", { url: r.url });
                    location.assign("/studio/research?event=" + e.id);
                  })
                }
              >
                研究 →
              </button>
            </article>
          ))}
      </section>
    </>
  );
}

export function SecurityPicker({
  group,
  items,
  position,
  refresh,
}: {
  group: string;
  items: Item[];
  position: (r: Item) => void;
  refresh: () => Promise<void>;
}) {
  const [q, Q] = useState(""),
    [rows, R] = useState<Item[]>([]),
    [rev, V] = useState(0),
    [msg, M] = useState(""),
    [busy, B] = useState(false),
    [brief, S] = useState<Item>();
  useEffect(() => {
    api(root + "briefings/latest")
      .then(S)
      .catch((e) => M(e.message));
  }, []);
  useEffect(() => {
    let active = true;
    const timer = setTimeout(() => {
      if (q.trim())
        api(root + "securities/search?q=" + encodeURIComponent(q.trim()))
          .then((r) => {
            if (active) R(r);
          })
          .catch((e) => {
            if (active) M(e.message);
          });
      else R([]);
    }, 250);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [q, rev]);
  async function run(fn: () => Promise<string>) {
    B(true);
    try {
      M(await fn());
      await refresh();
      V((n) => n + 1);
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section className="panel">
      <div className="section-title">
        <h2>证券直选</h2>
        <a href="/studio/market">{brief?.headline}　查看完整简报 →</a>
      </div>
      <input
        className="security-query"
        aria-label="证券搜索"
        role="combobox"
        aria-expanded={!!q && !!rows.length}
        aria-controls="security-results"
        value={q}
        onChange={(e) => Q(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") Q("");
        }}
        placeholder="输入股票代码、中文名或拼音首字母，如 000001 / 平安 / payh"
      />
      <div id="security-results">
        {rows.map((r) => {
          const added = items.some(
            (i) => i.group_id === group && i.symbol === r.symbol,
          );
          return (
            <article className="security-row" key={r.symbol}>
              <div>
                <b>
                  {r.name}　{r.symbol}
                </b>
                <small>
                  {r.exchange} · {r.industry || "行业待分类"} ·{" "}
                  {r.latest_price ?? "待补行情"}{" "}
                  <span className={r.change_pct>0?"gain":r.change_pct<0?"loss":""}>{r.change_pct != null && r.change_pct + "%"}</span>
                </small>
              </div>
              <div>
                <button
                  disabled={added || busy || !group}
                  onClick={() =>
                    run(async () => {
                      await api(root + "watchlist", {
                        group_id: group,
                        symbol: r.symbol,
                        name: r.name,
                      });
                      return "已加入当前分组";
                    })
                  }
                >
                  {added ? "已自选" : "+ 加自选"}
                </button>
                　
                <button
                  onClick={() =>
                    position({
                      symbol: r.symbol,
                      name: r.name,
                      shares: "",
                      avg_cost: r.latest_price ?? "",
                      quick: true,
                    })
                  }
                >
                  + 记持仓
                </button><StockDecision symbol={r.symbol}/>
              </div>
            </article>
          );
        })}
      </div>
      <div className="toolbar">
        <button
          disabled={busy}
          onClick={() =>
            run(
              async () =>
                (await api(root + "market/sync-securities", {})).message,
            )
          }
        >
          同步全市场证券库
        </button>
        <button
          disabled={busy}
          onClick={() =>
            run(async () => {
              const r = await api(root + "market/sync-bars", {});
              return r.items.length
                ? "日线同步 · " + freshness[r.data_freshness]
                : "请先添加持仓或自选股";
            })
          }
        >
          同步持仓与自选行情
        </button>
      </div>
      {(busy || msg) && <small role="status">{busy ? "正在更新…" : msg}</small>}
    </section>
  );
}
