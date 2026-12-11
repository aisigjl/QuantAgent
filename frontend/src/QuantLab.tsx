import { useEffect, useState } from "react";
import { api, type Item } from "./api";
import {
  ExecutionSettings,
  Costs,
  Evidence,
  pct,
  templates,
} from "./ResearchEvidence";
export function QuantLab({ strategy = false }: { strategy?: boolean }) {
  const [catalog, C] = useState<Item[]>([]),
    [ids, F] = useState(["mom_nd", "mom_long_nd", "rev_short_nd"]),
    [pool, P] = useState("builtin_pingan_frozen"),
    [window, W] = useState(20),
    [method, M] = useState("equal_weight"),
    [flags, G] = useState<Item>({
      winsorize_mad: true,
      neutralize_industry: false,
      neutralize_size: false,
    }),
    [opt, O] = useState<Item>({
      strategy_template: "top_k_equal_weight",
      execution_constraints: {},
    }),
    [other, U] = useState("inv_vol_weighting"),
    [res, R] = useState<Item>(),
    [err, E] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    api("/finance/factors/catalog")
      .then(C)
      .catch((e) => E(e.message));
  }, []);
  const name = (k: string) => catalog.find((c) => c.factor_id === k)?.name ?? k;
  async function run(kind: string) {
    B(true);
    E("");
    R(undefined);
    try {
      const first = catalog.find((c) => c.factor_id === ids[0]);
      const params = first?.params_schema?.window ? { window } : {};
      const body = {
        pool_id: pool,
        factor_id: ids[0],
        params,
        ...opt,
        ...flags,
      };
      if (kind === "strategy" || kind === "compare") {
        const choices =
          kind === "compare"
            ? [opt.strategy_template, other]
            : [opt.strategy_template];
        const rows = await Promise.all(
          choices.map(async (t) => ({
            title: templates[t] ?? "既有策略",
            ...(await api("/finance/strategies/evaluate", {
              ...body,
              strategy_template: t,
            })),
          })),
        );
        R({ rows });
      } else {
        const args = {
          dataset_id: pool,
          factors: ids.map((id, i) => ({
            factor_id: id,
            params: i === 0 ? params : {},
          })),
          ...flags,
          method,
        };
        R(await api("/finance/factors/" + kind, args));
      }
    } catch (e) {
      E((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section className="panel quantlab">
      <h2>{strategy ? "同因子策略回测" : "截面因子实验"}</h2>
      <div className="toolbar">
        <label>
          主因子
          <select
            value={ids[0]}
            onChange={(e) => {
              F([
                e.target.value,
                ...ids.slice(1).filter((x) => x !== e.target.value),
              ]);
              W(
                catalog.find((c) => c.factor_id === e.target.value)
                  ?.params_schema?.window?.default ?? 20,
              );
            }}
          >
            {catalog.map((c) => (
              <option key={c.factor_id} value={c.factor_id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        {catalog.find((c) => c.factor_id === ids[0])?.params_schema?.window && (
          <label>
            窗口（交易日）
            <input
              type="number"
              min={1}
              max={252}
              value={window}
              onChange={(e) => W(+e.target.value)}
            />
          </label>
        )}
        <label>
          股票池
          <select value={pool} onChange={(e) => P(e.target.value)}>
            {Object.entries({
              builtin_pingan_frozen: "平安银行冻结样本",
              dividend_low_vol: "红利低波代表池",
              hs300_core_sample: "沪深 300 跨行业代表池",
              my_watchlist_and_positions: "我的自选池",
            }).map(([k, n]) => (
              <option key={k} value={k}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="toolbar labchecks">
        {Object.entries({
          winsorize_mad: "MAD 去极值与标准化",
          neutralize_industry: "行业中性化",
          neutralize_size: "成交额代理中性化",
        }).map(([k, n]) => (
          <label key={k}>
            <input
              type="checkbox"
              checked={flags[k]}
              onChange={(e) => G({ ...flags, [k]: e.target.checked })}
            />
            {n}
          </label>
        ))}
      </div>
      {strategy ? (
        <>
          <ExecutionSettings value={opt} onChange={O} />
          <div className="toolbar">
            <button
              className="primary"
              disabled={busy}
              onClick={() => run("strategy")}
            >
              运行回测
            </button>
            <select
              aria-label="对比模板"
              value={other}
              onChange={(e) => U(e.target.value)}
            >
              {Object.entries(templates).map(([k, n]) => (
                <option key={k} value={k}>
                  {n}
                </option>
              ))}
            </select>
            <button
              disabled={busy || opt.strategy_template === other}
              onClick={() => run("compare")}
            >
              同因子对比另一策略
            </button>
          </div>
        </>
      ) : (
        <>
          <h3>组合因子 · 已选 {ids.length} / 8</h3>
          <div className="toolbar labchecks">
            {catalog
              .filter((c) => c.formula_dsl || c.source === "custom")
              .map((c) => (
                <label key={c.factor_id}>
                  <input
                    type="checkbox"
                    checked={ids.includes(c.factor_id)}
                    disabled={
                      ids[0] === c.factor_id ||
                      (!ids.includes(c.factor_id) && ids.length >= 8)
                    }
                    onChange={(e) =>
                      F(
                        e.target.checked
                          ? [...ids, c.factor_id]
                          : ids.filter((s) => s !== c.factor_id),
                      )
                    }
                  />
                  {c.name}
                </label>
              ))}
          </div>
          <div className="toolbar">
            <button
              className="primary"
              disabled={busy || ids.length < 2}
              onClick={() => run("correlation-matrix")}
            >
              计算相关性矩阵
            </button>
            <select
              aria-label="合成方式"
              value={method}
              onChange={(e) => M(e.target.value)}
            >
              <option value="equal_weight">等权合成</option>
              <option value="ic_ir_weight">历史 IC-IR 加权</option>
            </select>
            <button
              disabled={busy || ids.length < 2}
              onClick={() => run("composite-evaluate")}
            >
              检验复合因子
            </button>
          </div>
        </>
      )}
      {busy && <p role="status">正在逐日计算…</p>}
      {err && <p role="alert">{err}</p>}
      {res?.matrix && (
        <>
          <h3>截面 Spearman 相关性</h3>
          <div className="lab-scroll">
            <table>
              <thead>
                <tr>
                  <th>因子</th>
                  {ids.map((id) => (
                    <th key={id}>{name(id)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {res.matrix.map((row: (number | null)[], i: number) => (
                  <tr key={i}>
                    <th>{name(ids[i])}</th>
                    {row.map((v, j) => (
                      <td
                        key={j}
                        className={
                          i !== j && v !== null && Math.abs(v) >= 0.7
                            ? "redundant"
                            : ""
                        }
                      >
                        {v?.toFixed(2) ?? "—"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>高相关因子对（|r| ≥ 0.70） · {res.redundant_pairs.length} 组</p>
        </>
      )}
      {res?.metrics && (
        <>
          <h3>复合因子检验</h3>
          <p>
            平均 Rank IC {res.metrics.rank_ic_mean?.toFixed(4) ?? "—"}　有效截面{" "}
            {res.metrics.valid_dates} 日
          </p>
          {res.metrics.daily
            .filter((d: Item) => d.top_return != null)
            .slice(-1)
            .map((d: Item) => (
              <p key={d.date}>
                {d.date}　高分层收益 {pct(d.top_return)}　低分层收益{" "}
                {pct(d.bottom_return)}
              </p>
            ))}
        </>
      )}
      {res?.rows?.map((r: Item, i: number) => (
        <article key={i}>
          <h3>{r.title}</h3>
          <Costs bt={r.backtest} />
          <Evidence trace={r.transparency} />
        </article>
      ))}
    </section>
  );
}
