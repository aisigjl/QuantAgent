import { lazy, Suspense, useEffect, useRef, useState } from "react";
import {
  BrowserRouter,
  Routes,
  Route,
  NavLink,
  useLocation,
  useNavigate,
  useParams,
  Navigate,
} from "react-router-dom";
import { api, Item } from "./api";
import { Market, Chat, Settings } from "./WorkspacePages";
import "./styles/warm.css";
const Stock = lazy(() =>
  import("./StockRoom").then((m) => ({ default: m.StockRoom })),
);
const Lab = lazy(() => import("./StrategyLab"));
const Assets = lazy(() =>
  import("./PersonalAssets").then((m) => ({ default: m.PersonalAssets })),
);
const tabs = [
  ["/market", "市场与驾驶舱"],
  ["/stock", "个股作战室"],
  ["/chat", "研究对话"],
  ["/lab", "策略与因子"],
  ["/portfolio", "资产与复盘"],
  ["/settings", "技能与配置"],
];
function Room() {
  const { symbol } = useParams();
  return <Stock key={symbol} symbol={symbol!} />;
}
function DefaultStock() {
  const go = useNavigate();
  useEffect(() => {
    let alive = true;
    Promise.all([api("/finance/watchlist"), api("/market/overview")]).then(
      ([w, m]) => {
        if (alive)
          go(
            "/stock/" +
              (w.positions[0]?.symbol ||
                w.items[0]?.symbol ||
                m.hot_stocks[0]?.code?.slice(-6) ||
                "600519"),
            { replace: true },
          );
      },
    );
    return () => {
      alive = false;
    };
  }, []);
  return null;
}
function Shell() {
  const [query, Q] = useState(""),
    [rows, R] = useState<Item[]>([]);
  const input = useRef<HTMLInputElement>(null),
    go = useNavigate(),
    loc = useLocation();
  useEffect(() => {
    Q("");
    R([]);
    window.scrollTo(0, 0);
  }, [loc.pathname]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        input.current?.focus();
      }
      if (e.key === "Escape") {
        Q("");
        input.current?.blur();
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, []);
  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      if (query.trim())
        api("/finance/securities/search?q=" + encodeURIComponent(query))
          .then((v) => live && R(v))
          .catch(() => R([]));
      else R([]);
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [query]);
  return (
    <>
      <header className="mast">
        <div className="brand">
          QuantAgent <small>· 量化研究工作台</small>
        </div>
        <nav>
          {tabs.map(([path, title]) => (
            <NavLink key={path} to={path}>
              {title}
            </NavLink>
          ))}
        </nav>
        <div className="search">
          <input
            aria-label="全局搜股"
            ref={input}
            value={query}
            placeholder="搜股　⌘K"
            onChange={(e) => Q(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && rows[0]) go("/stock/" + rows[0].symbol);
            }}
          />
          {query && rows.length > 0 && (
            <div className="results">
              {rows.map((r) => (
                <button key={r.symbol} onClick={() => go("/stock/" + r.symbol)}>
                  {r.name}　{r.symbol}
                </button>
              ))}
            </div>
          )}
        </div>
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
