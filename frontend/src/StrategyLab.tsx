import { lazy, Suspense, useEffect, useState } from "react";
import { api, type Item } from "./api";
import { TargetUniversePicker } from "./TargetUniversePicker";
const Comparison = lazy(() => import("./ReturnComparison"));
const tabs: Record<string, string> = {
  strategy: "策略回测与对比",
  factors: "因子工坊",
  paper: "纸面策略模拟盘",
};
const names = (rows: Item[]) =>
  rows.map((r) => r.name + " " + r.symbol).join("、");
export default function StrategyLab() {
  const [tab, T] = useState(
      new URLSearchParams(location.search).get("tab") || "strategy",
    ),
    [stocks, S] = useState<Item[]>([]),
    [factors, F] = useState<Item[]>([]),
    [factor, A] = useState("tech.return_5d"),
    [dsl, D] = useState(""),
    [template, Template] = useState("top_k_equal_weight"),
    [capital, C] = useState(100000),
    [days, Y] = useState(250),
    [pro, P] = useState(false),
    [out, O] = useState<Item>(),
    [paper, H] = useState<Item>(),
    [papers, L] = useState<Item[]>([]),
    [busy, B] = useState(false),
    [error, E] = useState("");
  useEffect(() => {
    Promise.all([
      api("/finance/factors/catalog"),
      api("/finance/paper/portfolios"),
    ])
      .then(([f, p]) => {
        F(f);
        L(p.filter((r: Item) => r.portfolio_mode === "strategy_paper"));
      })
      .catch((e) => E(e.message));
  }, []);
  function tabTo(t: string) {
    T(t);
    history.replaceState(null, "", "?tab=" + t);
  }
  function reset() {
    O(undefined);
    E("");
  }
  async function work(fn: () => Promise<void>) {
    B(true);
    E("");
    try {
      await fn();
    } catch (e) {
      E((e as Error).message);
    } finally {
      B(false);
    }
  }
  const selection = {
      factor_id: factor,
      dsl_expression: factor === "draft" ? dsl : undefined,
    },
    symbols = stocks.map((r) => r.symbol);
  async function run() {
    tabTo("strategy");
    reset();
    await work(async () => {
      const r = await api("/finance/strategies/beginner", {
        idea: factor,
        strategy_template: template,
        symbols,
        dsl_expression: selection.dsl_expression,
        capital,
        sessions: days,
      });
      O({
        ...r,
        members: r.symbols.map((s: string) =>
          stocks.find((v) => v.symbol === s),
        ),
        factorName:
          factor === "draft"
            ? dsl
            : factors.find((f) => f.factor_id === factor)?.name,
      });
    });
  }
  async function create() {
    await work(async () => {
      const r = await api("/finance/paper/portfolios", {
        name: (out?.factorName || "因子策略") + " · " + names(stocks),
        symbols,
        selection,
        mode: symbols.length === 1 ? "timing" : "rank",
        initial_cash: capital,
        count: 10,
        strategy_template: out?.strategy_template || template,
        execution_constraints: {},
      });
      H(r);
      L([r, ...papers]);
      tabTo("paper");
    });
  }
  return (
    <>
      <div className="toolbar tab-strip">
        {Object.entries(tabs).map(([k, n]) => (
          <button
            disabled={busy}
            aria-pressed={tab === k}
            key={k}
            onClick={() => tabTo(k)}
          >
            {n}
          </button>
        ))}
      </div>
      <fieldset
        disabled={busy}
        style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}
      >
        <TargetUniversePicker
          value={stocks}
          onChange={(v) => {
            S(v);
            reset();
          }}
        />
        <section className="panel">
          <div className="section-title">
            <h2>{tabs[tab]}</h2>
            {tab === "strategy" && (
              <button onClick={() => P(!pro)}>
                {pro ? "新手模式" : "专业模式"}
              </button>
            )}
          </div>
          <div className="toolbar">
            <label>
              因子
              <select
                aria-label="因子"
                value={factor}
                onChange={(e) => {
                  A(e.target.value);
                  reset();
                }}
              >
                {factors.map((f) => (
                  <option key={f.factor_id} value={f.factor_id}>
                    {f.factor_id === "tech.return_5d" ? "5日收益率" : f.name}
                  </option>
                ))}
                <option value="draft">自定义 DSL</option>
              </select>
            </label>
            {factor === "draft" && (
              <label>
                因子表达式
                <input
                  value={dsl}
                  onChange={(e) => {
                    D(e.target.value);
                    reset();
                  }}
                />
              </label>
            )}
            <label>
              策略模板
              <select
                aria-label="策略模板"
                value={template}
                onChange={(e) => {
                  Template(e.target.value);
                  reset();
                }}
              >
                {Object.entries({
                  top_k_equal_weight: "排名等权",
                  score_weighted_long_only: "按得分配权",
                  inv_vol_weighting: "低波动加权",
                  drawdown_guard_defensive: "回撤防守",
                }).map(([k, n]) => (
                  <option key={k} value={k}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              本金（元）
              <input
                type="number"
                value={capital}
                onChange={(e) => {
                  C(+e.target.value);
                  reset();
                }}
              />
            </label>
            {tab !== "paper" && (
              <label>
                观察区间
                <select
                  value={days}
                  onChange={(e) => {
                    Y(+e.target.value);
                    reset();
                  }}
                >
                  {[250, 500, 750].map((d, i) => (
                    <option key={d} value={d}>
                      近{["一", "两", "三"][i]}年
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>
          <button
            disabled={!stocks.length || busy}
            onClick={tab === "paper" ? create : run}
          >
            {busy
              ? "计算中…"
              : tab === "paper"
                ? "创建纸面模拟盘"
                : tab === "factors"
                  ? "用此因子立即回测"
                  : "运行回测"}
          </button>
        </section>
      </fieldset>
      {error && <p role="alert">{error}</p>}
      {tab === "strategy" && out && (
        <section className="panel" id="backtest-result">
          <h2>本次检验标的（{out.members.length} 只）</h2>
          <p>{names(out.members)}</p>
          <p>
            {out.factorName} · {out.sessions} 个交易日 · 累计收益 {out.profit}{" "}
            元
          </p>
          <Suspense>
            <Comparison result={out} />
          </Suspense>
          <h3>选股打分与排名</h3>
          {Object.entries(out.scores)
            .sort((a, b) => Number(b[1]) - Number(a[1]))
            .map(([s, v], i) => (
              <p key={s}>
                {i + 1}. {stocks.find((r) => r.symbol === s)?.name} {s} ·{" "}
                {v == null ? "暂无数据" : Number(v).toFixed(4)}
              </p>
            ))}
          <p>
            Rank IC ·{" "}
            {out.rank_ic == null
              ? "横截面有效样本不足"
              : out.rank_ic.toFixed(3)}
          </p>
          {pro && (
            <p>
              Sortino {out.performance.sortino?.toFixed(3)} · CVaR{" "}
              {Number(out.performance.cvar95 * 100).toFixed(2)}% · 胜率{" "}
              {Number(out.performance.win_rate * 100).toFixed(1)}%
            </p>
          )}
          <button disabled={busy} onClick={create}>
            转入纸面模拟盘
          </button>
        </section>
      )}
      {tab === "paper" && (
        <section className="panel">
          <label>
            已创建的策略盘
            <select
              value={paper?.id || ""}
              onChange={(e) =>
                work(async () =>
                  H(await api("/finance/paper/portfolios/" + e.target.value)),
                )
              }
            >
              <option value="" disabled>
                选择策略盘
              </option>
              {papers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
          {paper && (
            <>
              <h2>本次模拟标的（{paper.universe.length} 只）</h2>
              <p>{names(paper.universe)}</p>
              <button
                disabled={busy || !paper.next_date}
                onClick={() =>
                  work(async () =>
                    H(
                      await api(
                        "/finance/paper/portfolios/" + paper.id + "/step",
                        { as_of_date: paper.next_date, steps: 1 },
                      ),
                    ),
                  )
                }
              >
                推进 1 日
              </button>
              <p>
                结算日 {paper.last_run_date || "等待推进"} · 总资产{" "}
                {paper.total_assets.toFixed(2)} 元 · 净值{" "}
                {paper.history.at(-1)?.nav.toFixed(4) || "1.0000"}
              </p>
              {paper.positions.map((r: Item) => (
                <p key={r.symbol}>
                  {r.name} {r.symbol} · {r.shares} 股
                </p>
              ))}
            </>
          )}
        </section>
      )}
    </>
  );
}
