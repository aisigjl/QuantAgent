import { useEffect, useState } from "react";
import { api, Item } from "./api";
import { Link } from "react-router-dom";
const templates = [
  ["量价背离反转", "价格创近期新低、成交量萎缩，结合短期乖离率"],
  ["情感与动量共振", "新闻情感衰减因子与 20 日动量截面排名共振"],
  ["低波动红利防御", "高股息率及低 20 日下行波动率"],
  ["PIT 财报预期差", "按披露日对齐 ROE 改善与合理 PE"],
  ["资金拥挤度排雷", "过滤高换手率、高波动的追高标的"],
];
const fmt = (n: number | null, scale = 1) =>
  n == null ? "—" : (n * scale).toFixed(2);
export function FactorStudio({
  stocks,
  catalog,
  reload,
  run,
}: {
  stocks: Item[];
  catalog: Item[];
  reload: () => Promise<void>;
  run: (expr: string) => Promise<void>;
}) {
  const [prompt, P] = useState(""),
    [horizon, H] = useState(5),
    [style, S] = useState("均衡"),
    [neutral, N] = useState(false),
    [draft, D] = useState<Item>(),
    [chosen, C] = useState<string[]>([]),
    [rolling, W] = useState(false),
    [report, R] = useState<Item>(),
    [msg, M] = useState(""),
    [busy, B] = useState(false),
    [pick, Q] = useState("");
  const favorites = catalog.filter(
    (r) =>
      r.source === "custom" && !Object.keys(r.composite_factors || {}).length,
  );
  useEffect(() => R(undefined), [chosen, rolling, stocks]);
  async function act(fn: () => Promise<void>) {
    B(true);
    M("");
    try {
      await fn();
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  async function save(v: Item) {
    await api("/finance/factors", {
      name: v.name,
      dsl_expression: v.dsl_expression || v.formula_dsl,
      raw_prompt: v.raw_prompt || "",
      plain_explanation: v.plain_explanation || v.plain_description || "",
    });
    await reload();
    M("已加入自选因子池");
  }
  const single = report ? (Object.values(report.single) as Item[]) : [];
  const best = single
    .filter((r) => r.icir != null)
    .sort((a, b) => b.icir - a.icir)[0];
  return (
    <section className="panel">
      <h2>AI 因子共创</h2>
      <div className="toolbar">
        {templates.map(([n, v]) => (
          <button key={n} onClick={() => P(v)}>
            {n}
          </button>
        ))}
      </div>
      <textarea
        aria-label="因子想法"
        value={prompt}
        onChange={(e) => P(e.target.value)}
        placeholder="描述想检验的经济假设"
      />
      <details>
        <summary>提示词参数</summary>
        <label>
          持有周期
          <select value={horizon} onChange={(e) => H(+e.target.value)}>
            {[5, 10, 20].map((v) => (
              <option key={v} value={v}>
                {v} 日
              </option>
            ))}
          </select>
        </label>
        <label>
          风格偏好
          <input value={style} onChange={(e) => S(e.target.value)} />
        </label>
        <label>
          <input
            type="checkbox"
            checked={neutral}
            onChange={(e) => N(e.target.checked)}
          />
          要求中性化
        </label>
      </details>
      <button
        disabled={busy || !prompt.trim()}
        onClick={() =>
          act(async () =>
            D(
              await api("/finance/factors/generate", {
                prompt,
                horizon,
                style,
                neutral,
              }),
            ),
          )
        }
      >
        生成并校验因子
      </button>
      {draft && (
        <article>
          <h3>{draft.name}</h3>
          <p>{draft.plain_explanation}</p>
          <code>{draft.dsl_expression}</code>
          <p>✓ AST 零未来函数通过 · 修正 {draft.repairs} 次</p>
          <button disabled={busy} onClick={() => act(() => save(draft))}>
            收藏生成因子
          </button>
          <button
            disabled={busy}
            onClick={() => act(() => run(draft.dsl_expression))}
          >
            立即回测
          </button>
        </article>
      )}
      <h3>我的自选因子池</h3>
      <select
        aria-label="选择内置因子"
        value={pick}
        onChange={(e) => Q(e.target.value)}
      >
        <option value="">选择内置因子</option>
        {catalog
          .filter((r) => r.source !== "custom")
          .map((r) => (
            <option key={r.factor_id} value={r.factor_id}>
              {r.name}
            </option>
          ))}
      </select>
      <button
        disabled={!pick || busy}
        onClick={() =>
          act(async () => {
            await api("/finance/factors/favorite", { id: pick });
            await reload();
            M("已收藏");
          })
        }
      >
        加入自选
      </button>
      <div className="toolbar">
        {favorites.map((r) => (
          <label key={r.factor_id}>
            <input
              type="checkbox"
              checked={chosen.includes(r.factor_id)}
              disabled={!chosen.includes(r.factor_id) && chosen.length >= 5}
              onChange={(e) =>
                C(
                  e.target.checked
                    ? [...chosen, r.factor_id]
                    : chosen.filter((id) => id !== r.factor_id),
                )
              }
            />
            {r.name}
            {r.last_metrics && (
              <small>
                {" "}
                · Rank IC {fmt(r.last_metrics.rank_ic)} · ICIR{" "}
                {fmt(r.last_metrics.icir)} · 多空年化{" "}
                {fmt(r.last_metrics.long_short, 100)}% · 胜率{" "}
                {fmt(r.last_metrics.win_rate, 100)}%
              </small>
            )}
          </label>
        ))}
      </div>
      <label>
        合成方式
        <select
          value={rolling ? "rolling" : "equal"}
          onChange={(e) => W(e.target.value === "rolling")}
        >
          <option value="equal">等权</option>
          <option value="rolling">滚动 ICIR</option>
        </select>
      </label>
      <button
        disabled={busy || chosen.length < 2}
        onClick={() =>
          act(async () => {
            R(
              await api("/finance/factors/composite", {
                factors: chosen,
                symbols: stocks.map((s) => s.symbol),
                rolling,
              }),
            );
            await reload();
          })
        }
      >
        运行组合诊断
      </button>
      {report && (
        <article>
          <h3>相关性矩阵</h3>
          <table>
            <tbody>
              {report.matrix.map((row: number[], i: number) => (
                <tr key={i}>
                  <th>
                    {favorites.find((f) => f.factor_id === chosen[i])?.name}
                  </th>
                  {row.map((n, j) => (
                    <td
                      key={j}
                      title={
                        favorites.find((f) => f.factor_id === chosen[j])?.name
                      }
                      style={{
                        background:
                          n == null
                            ? "white"
                            : "rgba(197,139,43," + Math.abs(n) * 0.6 + ")",
                      }}
                    >
                      {fmt(n)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {report.matrix.some((row: number[], i: number) =>
            row.some((n, j) => i !== j && Math.abs(n) > 0.8),
          ) && <p>因子相关性超过 0.8，可复核重复暴露。</p>}
          <h3>五组年化收益</h3>
          {report.combined.annual.map((v: number | null, i: number) => (
            <p key={i}>
              Q{i + 1}　
              <meter
                min={0}
                max={Math.max(0.01, ...report.combined.annual.map(Math.abs))}
                value={Math.abs(v || 0)}
              />
              　{fmt(v, 100)}%
            </p>
          ))}
          <p>
            单因子最高 ICIR {fmt(best?.icir)} · 组合 ICIR{" "}
            {fmt(report.combined.icir)} · 换手率{" "}
            {fmt(report.combined.turnover, 100)}% · 回撤改善{" "}
            {fmt(
              best?.drawdown == null
                ? null
                : best.drawdown - report.combined.drawdown,
              100,
            )}{" "}
            个百分点
          </p>
          <Link
            to="/chat"
            state={{
              factor:
                "组合研究 " +
                chosen
                  .map((id) => favorites.find((f) => f.factor_id === id)?.name)
                  .join("、") +
                " · " +
                (rolling ? "滚动 ICIR" : "等权") +
                " · 组合 ICIR " +
                fmt(report.combined.icir),
            }}
          >
            带入研究对话
          </Link>
        </article>
      )}
      {busy && <p role="status">正在计算…</p>}
      {msg && <p role="status">{msg}</p>}
    </section>
  );
}
