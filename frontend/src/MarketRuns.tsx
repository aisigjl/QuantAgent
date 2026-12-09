import { useEffect, useState } from "react";
import { api, type Item } from "./api";
function useData(path: string, refresh = 0) {
  const [value, setValue] = useState<any>(),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setError("");
    api(path)
      .then((v) => {
        if (active) setValue(v);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [path, refresh]);
  return { value, error };
}
export function Market() {
  const [rev, setRev] = useState(0);
  const news = useData("/market/headlines", rev),
    market = useData("/product/overview", rev);
  return (
    <>
      <section className="panel">
        <h2>市场指数</h2>
        <p>
          {market.value?.market_updated_at}{" "}
          {market.value?.market_stale && "· 缓存已过期"} {market.error}
        </p>
        <div className="market-strip">
          {(market.value?.indices?.length
            ? market.value.indices
            : ["上证指数", "深证成指", "创业板指", "沪深300"].map((name) => ({
                name,
              }))
          ).map((r: Item) => (
            <article key={r.name}>
              {r.name}
              <strong>{r.price ?? "暂无报价"}</strong>
              <small>{r.change_pct != null ? r.change_pct + "%" : ""}</small>
            </article>
          ))}
        </div>
      </section>
      <section className="panel">
        <div className="section-title">
          <h2>财联社与新浪财经快讯</h2>
          <button onClick={() => setRev((n) => n + 1)}>刷新快讯</button>
        </div>
        {news.error ||
          (!news.value
            ? "正在读取公开快讯…"
            : !news.value.length
              ? "暂未取得快讯"
              : "")}
        {news.value?.map((r: Item) => (
          <a
            className="run-row"
            key={r.url}
            href={r.url}
            target="_blank"
            rel="noreferrer"
          >
            <div>
              <b>{r.title}</b>
              <small>
                {r.source} · {r.time}
              </small>
            </div>
          </a>
        ))}
      </section>
    </>
  );
}
export function Runs() {
  const { value, error } = useData("/runs"),
    [filter, setFilter] = useState("");
  const status: Record<string, string> = {
    succeeded: "已完成",
    queued: "排队中",
    running: "运行中",
    failed: "失败",
    cancelled: "已取消",
    interrupted: "已中断",
  };
  return (
    <section className="panel">
      <label>
        搜索任务
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="名称、状态或编号"
        />
      </label>
      {error || (!value ? "正在读取任务…" : !value.length ? "暂无任务" : "")}
      {value
        ?.filter((r: Item) =>
          (r.title + r.id + (status[r.status] || r.status)).includes(filter),
        )
        .map((r: Item) => {
          const research = r.tool_id === "research.announcement";
          return (
            <a
              className="run-row"
              key={r.id}
              href={
                research
                  ? "/studio/runs/" + r.id
                  : "/studio/?page=任务与成果&run_id=" + r.id
              }
            >
              <div>
                <b>{r.title}</b>
                <small>
                  {new Date(r.created_at).toLocaleString("zh-CN")} ·{" "}
                  {r.id.slice(0, 8)}
                </small>
              </div>
              {research && r.status === "succeeded" && (
                <span className="pill">
                  {r.input?.source_run_id ? "冻结复算完成" : "可独立复算"}
                </span>
              )}
              <span>{status[r.status] || r.status}</span>
            </a>
          );
        })}
    </section>
  );
}
