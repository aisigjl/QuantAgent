import {IndustryUniverse} from "./IndustryUniverse";
import { ListPlus } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
export function TargetUniversePicker({
  value,
  onChange,
}: {
  value: Item[];
  onChange: (v: Item[]) => void;
}) {
  const [mode, M] = useState("透明代表池"),
    [query, Q] = useState(""),
    [assetMarket, Market] = useState("ALL"),
    [pool, P] = useState("hs300_core_sample"),
    [pools, Ps] = useState<Item[]>([]),
    [holdings, H] = useState<Item[]>([]),
    [watchlist, W] = useState<Item[]>([]),
    [rows, R] = useState<Item[]>([]),
    [error, E] = useState("");
  useEffect(() => {
    Promise.all([
      api("/finance/watchlist"),
      api("/finance/pools"),
    ])
      .then(([w, p]) => {
        const unique = (rows:Item[]) => Array.from(new Map(rows.map(r=>[r.symbol,r])).values());
        H(unique(w.positions)); W(unique(w.items));
        Ps(
          p.filter(
            (r: Item) =>
              r.members.length > 0 && r.id !== "my_watchlist_and_positions",
          ),
        );
      })
      .catch((e) => E(e.message));
  }, []);
  useEffect(() => {
    let live = true;
    R([]);
    const pending =
      mode === "我的持仓池" || mode === "自选股池"
        ? Promise.resolve(mode === "我的持仓池" ? holdings : watchlist)
        : mode === "透明代表池"
          ? Promise.resolve(pools.find((p) => p.id === pool)?.members || [])
          : mode === "按行业板块" || !query.trim()
            ? Promise.resolve([])
            : api("/finance/securities/search?limit=100&asset_market="+assetMarket+"&q="+encodeURIComponent(query.trim()));
    pending
      .then((r: Item[]) => live && R(r))
      .catch((e) => live && E(e.message));
    return () => {
      live = false;
    };
  }, [mode, query, pool, pools, holdings, watchlist, assetMarket]);
  const has = (s: string) => value.some((v) => v.symbol === s);
  return (
    <section className="panel universe-picker">
      <h2>选择目标股票池</h2>
      <div className="toolbar">
        {[
          "指定单股 / 手动多选",
          "我的持仓池", "自选股池",
          "按行业板块",
          "透明代表池",
        ].map((m) => (
          <button key={m} aria-pressed={mode === m} onClick={() => {M(m);Market("ALL"); onChange(m==="我的持仓池"?holdings:m==="自选股池"?watchlist:m==="透明代表池"?(pools.find(p=>p.id===pool)?.members||[]):[]); Q("");}}>
            {m}

          </button>
        ))}
      </div>
      {mode.startsWith("指定") ? (
        <label>
          搜索股票
          <span className="toolbar">{[["ALL","全部"],["CN_A","A股"],["CN_ETF","ETF"],["FOREIGN","港美股"]].map(([id,label])=><button type="button" key={id} aria-pressed={assetMarket===id} onClick={()=>Market(id)}>{label}</button>)}</span>
          <input
            value={query}
            placeholder="代码、名称或拼音首字母"
            onChange={(e) => Q(e.target.value)}
          />
        </label>
      ) : mode === "按行业板块" ? (
        <IndustryUniverse value={value} onChange={onChange}/>
      ) : mode === "透明代表池" ? (
        <label>
          代表池
          <select value={pool} onChange={(e) => {P(e.target.value);onChange(pools.find(p=>p.id===e.target.value)?.members||[])}}>
            <option value="">请选择</option>
            {pools.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      ) : null}
      <div className="toolbar">
        {rows.map((r) => (
          <button
            key={r.symbol}
            aria-pressed={has(r.symbol)}

            onClick={() =>
              onChange(
                has(r.symbol)
                  ? value.filter((v) => v.symbol !== r.symbol)
                  : [...value, r],
              )
            }
          >
            {r.name} {r.symbol}
          </button>
        ))}
        {rows.length > 0 && !mode.startsWith("指定") && (
          <button onClick={() => onChange(rows)}>
            <ListPlus aria-hidden="true" />全选当前池</button>
        )}
      </div>
      {mode!=="按行业板块"&&<div className="toolbar"><button onClick={()=>onChange([])}>清空已选</button><button onClick={()=>onChange(rows.slice(0,20))}>Top 20 快选</button></div>}
      {value.some(r=>r.execution_supported===false || (r.currency && r.currency!=="CNY")) && <p role="status">所选标的的交易撮合暂不支持，仍可查看个股分析并记录持仓。<a href={"/stock/"+value.find(r=>r.execution_supported===false || (r.currency && r.currency!=="CNY"))?.symbol}>打开个股分析 →</a></p>}
      <p>已选 {value.length} 只</p>
      <div className="toolbar">
        {value.map((r) => (
          <button
            className="stock-chip"
            aria-label={`移除 ${r.name} ${r.symbol}`}
            key={r.symbol}
            onClick={() => onChange(value.filter((v) => v.symbol !== r.symbol))}
          >
            {r.name} {r.symbol} ×
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
