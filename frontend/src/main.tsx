import React, { lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";
import { Studio } from "./Studio";
const App = lazy(() => import("./LegacyApp"));
const params = new URLSearchParams(location.search);
const oldRun = params.get("quant_run");
const old = location.pathname.split("/")[2];
const ticker = params.get("ticker");
const redirects: Record<string, string> = {
  research: ticker ? "/studio/stocks/" + ticker : "/studio/lab",
  factors: "/studio/lab?tab=factors",
  sandbox: ticker
    ? "/studio/stocks/" + ticker
    : params.has("ledger")
      ? "/studio/assets"
      : "/studio/lab?tab=" + (params.has("paper") ? "paper" : "strategy"),
  graph: "/studio/market?tab=events",
  watchlist: "/studio/assets" + location.search,
};
if (redirects[old]) location.replace(redirects[old]);
else if (oldRun && /^[0-9a-f]{32}$/.test(oldRun))
  location.replace("/studio/runs/" + oldRun);
else if (
  (location.pathname === "/studio/" || location.pathname === "/") &&
  (!params.has("page") ||
    (params.get("page") === "总览" && !params.has("event_id")))
)
  location.replace("/studio/market");
else
  createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <Suspense fallback={<p role="status">正在加载工作空间…</p>}>
        {params.has("page") && location.pathname === "/studio/" ? (
          <App />
        ) : (
          <Studio />
        )}
      </Suspense>
    </React.StrictMode>,
  );
