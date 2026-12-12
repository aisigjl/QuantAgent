import { Activity, ChartCandlestick, Command, MessagesSquare, PanelsTopLeft, Search, Settings2, SlidersHorizontal, Wallet } from "lucide-react";
import { lazy, Suspense, useEffect, useId, useRef, useState } from "react";
import {
  BrowserRouter,
  Routes,
  Route,
  Link,
  NavLink,
  useLocation,
  useNavigate,
  useParams,
  Navigate,
} from "react-router-dom";
import { api, Item } from "./api";
import { Market, Chat, Settings } from "./WorkspacePages";
import { AlertBell } from "./AlertBell";
import { StockLoading } from "./StockLoading";
import { HoverTip } from "./HoverTip";
import "./styles/warm.css";
const Stock = lazy(() =>
  import("./StockRoom").then((m) => ({ default: m.StockRoom })),
);
const Lab = lazy(() => import("./StrategyLab"));
const Assets = lazy(() =>
  import("./PersonalAssets").then((m) => ({ default: m.PersonalAssets })),
);
const tabs = [
  ["/market", "市场总览", PanelsTopLeft],
  ["/stock", "个股分析", ChartCandlestick],
  ["/chat", "研究对话", MessagesSquare],
  ["/lab", "策略与因子", SlidersHorizontal],
  ["/portfolio", "资产与复盘", Wallet],
  ["/settings", "技能与配置", Settings2],
] as const;
function Room() {
  const { symbol } = useParams();
  const { source, stockName } = useLocation().state ?? {};
  return (
    <>
      {source && <small>{source}</small>}
      <Suspense fallback={<StockLoading symbol={symbol!} name={stockName} />}>
        <Stock key={symbol} symbol={symbol!} name={stockName} />
      </Suspense>
    </>
  );
}
const lastStockKey = "quantagent.lastStock";
function DefaultStock() {
  const go = useNavigate();
  const fallbackExamples = [
    { code: "600519", name: "贵州茅台" },
    { code: "300750", name: "宁德时代" },
    { code: "601899", name: "紫金矿业" },
    { code: "000001", name: "平安银行" },
  ];
  const [examples, setExamples] = useState<Item[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    async function resolve() {
      const last = localStorage.getItem(lastStockKey);
      let symbol = last && /^(?:\d{6}|\d{5}\.HK|[A-Z]{1,6}(?:\.[A-Z])?)$/.test(last) ? last : "";
      let source = "";
      let stockName;
      if (!symbol) {
        const account = await api("/finance/watchlist");
        const selected = account.positions[0] ?? account.items[0];
        symbol = selected?.symbol;
        stockName = selected?.name;
        source = account.positions.length ? "来自我的持仓" : "来自我的自选";
      }
      if (!alive) return;
      if (symbol) {
        go("/stock/" + symbol, { replace: true, state: { source, stockName } });
        return;
      }
      setExamples([]);
      const market = await api("/market/overview");
      if (alive) setExamples(market.hot_stocks.slice(0, 4));
    }
    resolve().catch((e) => {
      if (alive) {
        setError(e.message);
        setExamples([]);
      }
    });
    return () => {
      alive = false;
    };
  }, [go]);
  if (!examples) return <p>正在读取选股记录…</p>;
  return (
    <section className="stock-guide">
      <h1>选择股票，查看分析</h1>
      <StockSearch guide />
      <h2>{examples.length ? "今日热门示例" : "选股示例"}</h2>
      <div className="hot-examples">
        {(examples.length ? examples : fallbackExamples).map((r) => (
          <Link key={r.code} to={"/stock/" + r.code.slice(-6)} state={{ stockName: r.name }}>
            {r.name}
            <small>{r.code.slice(-6)}</small>
          </Link>
        ))}
      </div>
      {!examples.length && (
        <p>
          {error || "热门行情待刷新"} · <Link to="/market">查看行情</Link>
        </p>
      )}
      <Link to="/portfolio?add=1">去资产页录入持仓 →</Link>
    </section>
  );
}
type StockQuery = { query: string; assetMarket: string };
export function StockSearch({ guide = false, inline = false }: { guide?: boolean; inline?: boolean }) {
  const [search, setSearch] = useState<StockQuery>({ query: "", assetMarket: "ALL" });
  const { query, assetMarket } = search;
  const [highlight, setHighlight] = useState(-1);
  const listId = useId();
  const local = guide || inline;
  useEffect(() => { setHighlight(-1); }, [search]);
  useEffect(() => {
    if (highlight >= 0) document.getElementById(listId + highlight)?.scrollIntoView({ block: "nearest" });
  }, [listId, highlight]);
  const [result, setResult] = useState<{ search: StockQuery; rows: Item[]; failed?: boolean }>();
  // Even if the user types A → B → A, only this exact request can be submitted.
  const current = result?.search === search ? result : undefined;
  const pendingEnter = useRef<StockQuery | null>(null);
  const input = useRef<HTMLInputElement>(null),
    go = useNavigate(),
    loc = useLocation();
  function clearSearch() {
    pendingEnter.current = null;
    setSearch((previous) => previous.query ? { ...previous, query: "" } : previous);
  }
  function selectStock({ symbol, name }: Item) {
    clearSearch();
    go("/stock/" + symbol, { state: { stockName: name } });
  }
  useEffect(() => {
    clearSearch();
    if (!local) window.scrollTo(0, 0);
  }, [loc.pathname]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (!local && (e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
      if (e.key === "Escape" && !e.isComposing) {
        clearSearch();
        input.current?.blur();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    if (!query.trim()) return;
    let live = true;
    const t = setTimeout(() => {
      api("/finance/securities/search?q=" + encodeURIComponent(query.trim()) + "&asset_market=" + assetMarket)
        .then((rows) => {
          if (live) setResult({ search, rows });
        })
        .catch(() => {
          if (live) setResult({ search, rows: [], failed: true });
        });
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [search]);
  useEffect(() => {
    if (!current || pendingEnter.current !== search) return;
    pendingEnter.current = null;
    if (current.rows.length) selectStock(current.rows[0]);
  }, [current, search]);
  return (
    <div className={inline ? "search search-inline" : guide ? "search search-guide" : "search search-global"}>
      <label className="search-field">
        <Search className="search-icon" aria-hidden="true" />
        <input
          type="text"
          role="combobox"
          aria-expanded={!!query.trim()}
          aria-controls={query.trim() ? listId : undefined}
          aria-activedescendant={highlight >= 0 ? listId + highlight : undefined}
          aria-autocomplete="list"
          aria-label={inline ? "切换分析标的" : guide ? "选股搜索" : "全局搜股"}
          aria-keyshortcuts={local ? undefined : "Control+K Meta+K"}
          ref={input}
          value={query}
          placeholder={inline ? "输入代码 / 名称切换标的" : guide ? "输入股票名称或代码" : "股票名称/代码"}
          onChange={(e) => setSearch({ query: e.target.value, assetMarket })}
          onBlur={() => { pendingEnter.current = null; }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || e.keyCode === 229 || !query.trim()) return;
            const count = current?.rows.length || 0;
            if (count && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
              e.preventDefault();
              const down = e.key === "ArrowDown";
              setHighlight(i => i < 0 ? (down ? 0 : count - 1) : (i + (down ? 1 : -1) + count) % count);
              return;
            }
            if (e.key !== "Enter") return;
            e.preventDefault();
            if (!current) pendingEnter.current = search;
            else if (current.rows.length) selectStock(current.rows[Math.max(0, highlight)]);
          }}
        />
        {!local && !query && (
          <HoverTip as="kbd" aria-hidden="true" tip={/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl+K"}>
            <Command size={12} strokeWidth={2.5} />K
          </HoverTip>
        )}
      </label>
      {query.trim() && (
        <div className="results">
          <div className="toolbar">
            {[["ALL","全部"],["CN_A","A股"],["CN_ETF","ETF"],["FOREIGN","港美股"]].map(([id,label]) => (
              <button key={id} aria-pressed={assetMarket === id}
                onClick={() => { if (assetMarket !== id) setSearch({ query, assetMarket: id }); }}>
                {label}
              </button>
            ))}
          </div>
          {!current ? <span role="status">正在搜索…</span> : current.failed ? (
            <button onClick={() => setSearch({ ...search })}>搜索失败，点击重试</button>
          ) : !current.rows.length && <span role="status">当前范围内没有匹配的证券</span>}
          <div role="listbox" id={listId} aria-label="匹配证券">{current?.rows.map((r, i) => (
            <button type="button" role="option" aria-selected={highlight === i} id={listId + i} key={r.symbol} onClick={() => selectStock(r)}>
              {r.name}　{r.symbol}
            </button>
          ))}</div>
        </div>
      )}
    </div>
  );
}
function Shell() {
  return (
    <>
      <header className="mast">
        <div className="brand">
          <span className="brand-symbol"><Activity aria-hidden="true" /></span>
          <span>QuantAgent<small>量化研究工作台</small></span>
        </div>
        <nav aria-label="主导航">
          {tabs.map(([path, title, Icon]) => (
            <NavLink key={path} to={path}>
              <Icon aria-hidden="true" />{title}
            </NavLink>
          ))}
        </nav>
        <AlertBell />
        <StockSearch />
      </header>
      <main className="workspace">
        <Suspense fallback={<p>正在载入…</p>}>
          <Routes>
            <Route path="/" element={<Navigate replace to="/market" />} />
            <Route path="/market" element={<Market />} />
            <Route path="/stock" element={<DefaultStock />} />
            <Route path="/stock/:symbol" element={<Room />} />
            <Route path="/chat" element={<Chat />} />
            <Route path="/lab" element={<Lab />} />
            <Route path="/portfolio" element={<Assets />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </Suspense>
      </main>
    </>
  );
}
export default function App() {
  return (
    <BrowserRouter>
      <Shell />
    </BrowserRouter>
  );
}
