import { api, type Item } from "./api";
import { useEffect } from "react";
import { Commands, Preference } from "./DeskTools";
import { ClosingJobs, WorkspaceBackup } from "./ClosingJobs";
import { lazy, Suspense, useState, useRef } from "react";
import "./studio.css";
const Market = lazy(() =>
  import("./MarketDesk").then((m) => ({ default: m.MarketDesk })),
);
const Runs = lazy(() =>
  import("./MarketRuns").then((m) => ({ default: m.Runs })),
);

const PersonalAssets = lazy(() =>
  import("./PersonalAssets").then((m) => ({ default: m.PersonalAssets })),
);

const AnnouncementResearch = lazy(() =>
  import("./AnnouncementResearch").then((m) => ({
    default: m.AnnouncementResearch,
  })),
);
const SkillCenter = lazy(() =>
  import("./SkillCenter").then((m) => ({ default: m.SkillCenter })),
);
const Connections = lazy(() =>
  import("./Connections").then((m) => ({ default: m.Connections })),
);
const DataQuality = lazy(() =>
  import("./DataQuality").then((m) => ({ default: m.DataQuality })),
);
const System = lazy(() =>
  import("./System").then((m) => ({ default: m.System })),
);
import { ContractSkills } from "./ContractResearch";
const StockRoom = lazy(() =>
  import("./StockRoom").then((m) => ({ default: m.StockRoom })),
);
const GraphResearch = lazy(() => import("./GraphResearch"));
const Lab = lazy(() => import("./StrategyLab"));
const groups: Record<string, string[]> = {
  "核心闭环（4 站）": ["market", "stocks", "lab", "assets"],
  系统与扩展: ["integrations", "runs", "settings"],
};
const menu: Record<string, string> = {
  market: "今日决策驾驶舱",
  stocks: "个股作战室",
  lab: "策略与因子实验室",
  assets: "我的资产与复盘",
  integrations: "Skill 与 MCP",
  runs: "运行审计与定时任务",
  settings: "设置",
};
export function Studio() {
  const [, , page = "market", id] = location.pathname.split("/");
  const params = new URLSearchParams(location.search),
    tab = params.get("tab");
  const navDialog = useRef<HTMLDialogElement>(null);
  const title = menu[page];
  const [q, Q] = useState("");
  const [matches, Matches] = useState<Item[]>([]);
  useEffect(() => {
    let active = true;
    if (q)
      api("/finance/securities/search?q=" + encodeURIComponent(q))
        .then((v) => active && Matches(v))
        .catch(() => active && Matches([]));
    else Matches([]);
    return () => {
      active = false;
    };
  }, [q]);
  const links = (
    <nav aria-label="工作空间导航">
      {Object.entries(groups).map(([group, paths]) => (
        <div className="navgroup" key={group}>
          <small>{group}</small>
          {paths.map((path) => (
            <a
              key={path}
              aria-current={page === path ? "page" : undefined}
              href={"/studio/" + path}
            >
              {menu[path]}
            </a>
          ))}
        </div>
      ))}
    </nav>
  );
  return (
    <div className="shell studio">
      <div className="mobile-top">
        <b>
          Quant<span>Agent</span>
        </b>
        <button
          aria-label="打开导航菜单"
          onClick={() => navDialog.current?.showModal()}
        >
          ☰
        </button>
      </div>
      <dialog ref={navDialog} className="mobile-drawer" aria-label="导航菜单">
        <button onClick={() => navDialog.current?.close()}>关闭菜单</button>
        {links}
      </dialog>
      <aside>
        <div className="brand">
          Quant<span>Agent</span>
          <small>个人金融研究平台</small>
        </div>
        {links}
        <Commands />
        <div className="aside-foot">
          <i /> 本机工作空间
        </div>
      </aside>
      <main>
        <header>
          <span>QuantAgent　 /　 {title || "工作空间"}</span>
        </header>
        <div className="studio-title">
          <h1>{title}</h1>
        </div>
        <Suspense
          fallback={
            <section className="panel" role="status">
              正在加载页面…
            </section>
          }
        >
          {page === "market" ? (
            <>
              <div className="toolbar">
                <a href="/studio/market">市场与持仓</a>
                <a href="/studio/market?tab=events">热点事件传导</a>
              </div>
              {tab === "events" ? <GraphResearch /> : <Market />}
            </>
          ) : page === "lab" ? (
            <Lab />
          ) : page === "assets" ? (
            <PersonalAssets />
          ) : page === "stocks" ? (
            id && /^\d{6}$/.test(id) ? (
              <StockRoom symbol={id} />
            ) : (
              <section className="panel">
                <label>
                  查找股票
                  <input
                    value={q}
                    onChange={(e) => Q(e.target.value)}
                    placeholder="代码、名称或拼音首字母"
                  />
                </label>
                {matches.map((r) => (
                  <p key={r.symbol}>
                    <a href={"/studio/stocks/" + r.symbol}>
                      {r.name} {r.symbol}
                    </a>
                  </p>
                ))}
              </section>
            )
          ) : page === "integrations" ? (
            <>
              <ContractSkills />
              <SkillCenter />
            </>
          ) : page === "runs" ? (
            id ? (
              <AnnouncementResearch />
            ) : (
              <>
                <Runs />
                <ClosingJobs />
              </>
            )
          ) : page === "settings" ? (
            <>
              <Connections />
              <DataQuality />
              <Preference />
              <System />
              <WorkspaceBackup />
            </>
          ) : (
            <a href="/studio/market">返回驾驶舱</a>
          )}
        </Suspense>
      </main>
    </div>
  );
}
