import SimpleStrategy from "./SimpleStrategy";
import { Commands, Preference } from "./DeskTools";
import { ClosingJobs, WorkspaceBackup } from "./ClosingJobs";
import { lazy, Suspense, useState, useRef } from "react";
import { Playbooks } from "./ResearchSkills";
import "./studio.css";
const Market = lazy(() =>
  import("./MarketDesk").then((m) => ({ default: m.MarketDesk })),
);
const Runs = lazy(() =>
  import("./MarketRuns").then((m) => ({ default: m.Runs })),
);
const FactorWorkshop = lazy(() =>
  import("./FactorWorkshop").then((m) => ({ default: m.FactorWorkshop })),
);
const PersonalAssets = lazy(() =>
  import("./PersonalAssets").then((m) => ({ default: m.PersonalAssets })),
);
const SandboxTabs = lazy(() =>
  import("./PortfolioSim").then((m) => ({ default: m.SandboxTabs })),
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
import { QuantLab } from "./QuantLab";
import { ContractResearch, ContractSkills } from "./ContractResearch";
const StockRoom=lazy(()=>import("./StockRoom").then(m=>({default:m.StockRoom})));
const GraphResearch = lazy(() => import("./GraphResearch"));
const groups: Record<string, string[]> = {
  知识层: ["market", "graph"],
  指标层: ["factors"],
  工具层: ["sandbox", "integrations"],
  调度框架: ["research", "runs", "watchlist"],
};
const menu: Record<string, string> = {
  graph: "事件传导图谱",
  research: "研究工作台",
  sandbox: "策略与风控沙盒",
  market: "今日决策驾驶舱",
  runs: "任务与复盘",
  watchlist: "我的资产与自选",
  factors: "因子工坊",
  integrations: "Skill 与集成",
  settings: "设置",
};
export function Studio() {
  const [, , page = "research", id] = location.pathname.split("/");
  const navDialog = useRef<HTMLDialogElement>(null);
  const title = page==="stocks"?"个股作战室":page === "runs" && id ? "研究详情" : menu[page];
  const [mode, setMode] = useState(
    new URLSearchParams(location.search).get("mode") ?? "single",
  );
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
      <a
        href="/studio/settings"
        aria-current={page === "settings" ? "page" : undefined}
      >
        设置
      </a>
    </nav>
  );
  return (
    <div className="shell studio">
      <div className="mobile-top">
        <b>
          Trade<span>AI</span>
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
          Trade<span>AI</span>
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
          <span>TradeAI　 /　 {title || "工作空间"}</span>
        </header>
        <div className="studio-title">
          <h1>
            {page === "research"
              ? "从一个问题，开始研究"
              : title || "页面不存在"}
          </h1>
          {page === "research" && <Playbooks />}
        </div>
        <Suspense
          fallback={
            <section className="panel" role="status">
              正在加载页面…
            </section>
          }
        >
          {page === "research" ||
          (page === "runs" && id && /^[0-9a-f]{32}$/.test(id)) ? (
            <>
              {page === "research" && (
                <div className="toolbar tab-strip">
                  {[
                    ["single", "单步研究"],
                    ["contract", "多 Agent 协作"],
                    ["compare", "策略模板对比"],
                  ].map(([k, n]) => (
                    <button
                      key={k}
                      aria-pressed={mode === k}
                      onClick={() => setMode(k)}
                    >
                      {n}
                    </button>
                  ))}
                </div>
              )}
              {page === "research" && mode === "contract" ? (
                <ContractResearch />
              ) : page === "research" && mode === "compare" ? (
                <SimpleStrategy/>
              ) : (
                <AnnouncementResearch />
              )}
            </>
          ) : page === "runs" && !id ? (
            <Runs />
          ) : page === "sandbox" ? (
            <SandboxTabs />
          ) : page==="stocks"&&id&&/^\d{6}$/.test(id)?<StockRoom key={id} symbol={id}/>: page === "graph" ? (
            <GraphResearch />
          ) : page === "market" ? (
            <Market />
          ) : page === "settings" ? (
            <>
              <Connections />
              <DataQuality />
              <Preference />
              <System />
              <ClosingJobs />
              <WorkspaceBackup />
            </>
          ) : ["watchlist", "factors", "integrations"].includes(page) ? (
            page === "factors" ? (
              <>
                <QuantLab />
                <FactorWorkshop />
              </>
            ) : page === "watchlist" ? (
              <PersonalAssets />
            ) : (
              <>
                <ContractSkills />
                <SkillCenter />
              </>
            )
          ) : (
            <a href="/studio/research">返回研究工作台</a>
          )}
        </Suspense>
      </main>
    </div>
  );
}
