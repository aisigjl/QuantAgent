import { useEffect, useState } from "react";
import { api, type Item } from "./api";
export function TodayDesk() {
  const [scene, S] = useState("pre_market"),
    [data, D] = useState<Item>(),
    [error, E] = useState(""),
    [rev, R] = useState(0);
  useEffect(() => {
    let live = true;
    D(undefined);
    E("");
    api("/finance/briefings/daily?session=" + scene + "&auto_refresh=true")
      .then((r) => live && D(r))
      .catch((e) => live && E(e.message));
    const timer = setTimeout(() => live && R((v) => v + 1), 300000);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [scene, rev]);
  return (
    <section className="panel">
      <div className="section-title">
        <h2>今日决策驾驶舱</h2>
        <small>
          {data
            ? "刷新于 " + new Date(data.as_of).toLocaleTimeString("zh-CN")
            : "正在更新行情…"}
        </small>
      </div>
      <div className="toolbar">
        {Object.entries({
          pre_market: "早盘前瞻",
          intraday: "盘中快评",
          post_market: "收盘复盘",
        }).map(([k, n]) => (
          <button key={k} aria-pressed={scene === k} onClick={() => S(k)}>
            {n}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          {data.alerts.map((a: Item) => (
            <article
              key={a.ledger_id + a.symbol}
              className={a.level === "danger" ? "warning" : "impact"}
            >
              <a href={"/studio/stocks/" + a.symbol}>
                {a.name} · {a.text}
              </a>
              {a.suggested && (
                <button
                  onClick={async () => {
                    try {
                      await api("/finance/briefings/protect", {
                        symbol: a.symbol,
                        ledger_id: a.ledger_id,
                        price: a.suggested,
                      });
                      R(rev + 1);
                    } catch (e) {
                      E((e as Error).message);
                    }
                  }}
                >
                  更新保护位
                </button>
              )}
            </article>
          ))}
          <p>
            {data.analysis.text}{" "}
            {data.analysis.refs.map((k: string) => (
              <a key={k} href={"#daily-" + k}>
                [{k}]{" "}
              </a>
            ))}
          </p>
          <div className="daily-sections">
            {Object.entries(data.sections).map(([k, r]: [string, any]) => (
              <article className="impact" key={k} id={"daily-" + k}>
                <h3>{r.title}</h3>
                {r.items.length ? (
                  r.items.map((v: string, i: number) => <p key={i}>{v}</p>)
                ) : !data.has_positions &&
                  ["持仓价格变动贡献", "持仓收盘归因"].includes(r.title) ? (
                  <a href="/studio/watchlist">去录入持仓，开启每日盈亏归因 →</a>
                ) : (
                  <p>本次未取得可核验记录。</p>
                )}
              </article>
            ))}
          </div>
          {scene === "post_market" && (
            <a href="/studio/watchlist?plans=1">打开待执行调仓清单</a>
          )}
          <small>
            报价截至 {data.quote_date || "最近可核验时点"} · 仅供研究参考
          </small>
        </>
      )}
    </section>
  );
}
