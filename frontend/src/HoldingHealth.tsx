import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, Item } from "./api";
import "./holding-health.css";

const empty = () => ({
  symbol: "",
  name: "",
  shares: 100,
  avg_cost: 1,
  account_name: "个人账户",
});
const money = (v: number | null) =>
  v == null
    ? "待核对"
    : v.toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }) + " 元";
const percent = (v: number | null) =>
  v == null ? "待核对" : (100 * v).toFixed(2) + "%";
function compare(before: string, after: string, preview: boolean) {
  return preview && before !== after ? before + " → " + after : after;
}

export function HoldingHealth({
  health,
  positions,
  refresh,
}: {
  health: Item;
  positions: Item[];
  refresh: (force?: boolean) => Promise<void>;
}) {
  const [draft, D] = useState<Item>(positions[0] || empty()),
    [preview, P] = useState<{ draft: Item; data: Item }>(),
    [sync, S] = useState(true),
    [busy, B] = useState(false),
    [drawer, Open] = useState(false),
    [msg, M] = useState(""),
    [expanded, X] = useState(false),
    [step, Step] = useState(100);
  const panel = useRef<HTMLElement>(null);
  const original = positions.find((r) => r.id === draft.id);
  const dirty = original
    ? draft.shares !== original.shares || draft.avg_cost !== original.avg_cost
    : !!draft.symbol;
  const valid =
    /^\d{6}$/.test(draft.symbol) &&
    draft.name.trim() &&
    Number.isSafeInteger(draft.shares) &&
    draft.shares >= 0 &&
    Number.isFinite(draft.avg_cost) &&
    draft.avg_cost > 0;
  const simulated = preview?.draft === draft ? preview.data : undefined;
  const display = simulated || health;
  useEffect(() => {
    let live = true;
    P(undefined);
    if (!dirty || !valid) return;
    const timer = setTimeout(
      () =>
        api("/assets/adjust/preview", draft)
          .then((data) => live && P({ draft, data }))
          .catch((e) => live && M(e.message)),
      150,
    );
    return () => {
      clearTimeout(timer);
      live = false;
    };
  }, [dirty, draft, valid]);
  function select(r: Item) {
    D({ ...r });
    M("");
    Open(true);
    panel.current?.focus({ preventScroll: true });
  }
  function reset() {
    D(original || positions[0] || empty());
    P(undefined);
    M("");
  }
  async function confirmChange() {
    if (!valid || !simulated || busy) return;
    if (!draft.shares && !confirm("确认清仓 " + draft.name + "？")) return;
    B(true);
    try {
      await api("/assets/adjust/confirm", { ...draft, log_review: sync });
      await refresh(true);
      D(empty());
      P(undefined);
      Open(false);
      M("已更新持仓账本");
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  const held = display.cards.filter((c: Item) => c.shares);
  const score = (h: Item) =>
    (h.health_score ?? "—") + " 分 · " + h.health_label;
  const concentration = (h: Item) =>
    h.max_position_pct == null
      ? "待核对"
      : "最大单票 " +
        (100 * h.max_position_pct).toFixed(1) +
        "% · " +
        (h.concentrated ? "超限" : "未超限");
  const kpis = [
    ["组合健康分", score(health), score(display)],
    ["仓位集中度", concentration(health), concentration(display)],
    ["止损预算", health.budget_summary, display.budget_summary],
    [
      "近 7 日关联公告",
      health.notices.length + " 条",
      display.notices.length + " 条",
    ],
  ];
  return (
    <div className="holding-desk">
      <section className="health-main">
        <div className="section-title">
          <h2>持仓体检</h2>
          <div>
            <small>
              上次体检{" "}
              {new Date(health.checked_at).toLocaleTimeString("zh-CN", {
                hour: "2-digit",
                minute: "2-digit",
              })}
              　
            </small>
            <button
              className="primary"
              disabled={busy}
              onClick={async () => {
                B(true);
                try {
                  await refresh(true);
                  D(empty());
                  P(undefined);
                  M("");
                } catch (e) {
                  M((e as Error).message);
                } finally {
                  B(false);
                }
              }}
            >
              重新体检
            </button>
          </div>
        </div>
        {msg && <p role="status">{msg}</p>}
        {dirty && (
          <p className="preview-label">
            {simulated ? "预览对比" : "正在核对调整参数"} · 确认后入账
          </p>
        )}
        <div className="diagnostic-kpis">
          {kpis.map(([name, b, a], i) => (
            <div key={name}>
              <small>{name}</small>
              {i === 3 ? (
                <button aria-expanded={expanded} onClick={() => X(!expanded)}>
                  {compare(b, a, !!simulated)}
                  {!display.notices.length ? " · 暂无已知重大风险" : ""} ▾
                </button>
              ) : (
                <strong>{compare(b, a, !!simulated)}</strong>
              )}
            </div>
          ))}
        </div>
        <details>
          <summary>健康分计算规则</summary>各持仓等权，健康持有扣 0
          分、波动留意扣 18 分、风控警戒扣 45 分。组合分为 100 减去平均扣分。
        </details>
        {expanded && (
          <section>
            {display.notices.length
              ? display.notices.map((n: Item) => (
                  <p key={n.url}>
                    <a href={n.url}>{n.title}</a>
                  </p>
                ))
              : "近 7 日未收录关联公告"}
          </section>
        )}
        <button
          className="mobile-adjust"
          onClick={() => select(positions[0] || empty())}
        >
          持仓快速调整
        </button>
        {!held.length && <p>当前没有持仓。</p>}
        {held.map((c: Item) => {
          const old = health.cards.find((r: Item) => r.symbol === c.symbol);
          const metrics = [
            ["仓位占比", percent(old?.position_pct), percent(c.position_pct)],
            ["持仓浮盈", money(old?.pnl), money(c.pnl)],
            [
              "近 20 日涨跌",
              percent(old?.factors["tech.return_20d"]),
              percent(c.factors["tech.return_20d"]),
            ],
            [
              "日均波动",
              percent(old?.factors["tech.volatility_20d"]),
              percent(c.factors["tech.volatility_20d"]),
            ],
          ];
          return (
            <article key={c.symbol} className="health-card">
              <div className="section-title">
                <h3>
                  {c.name} <small>{c.symbol}</small>{" "}
                  <span className={"risk-badge " + c.risk_level}>
                    {compare(old?.status || "新增", c.status, !!simulated)}
                  </span>
                </h3>
                <div className="toolbar">
                  <Link to={"/stock/" + c.symbol}>前往个股分析复核 →</Link>
                  <button
                    disabled={dirty || busy}
                    onClick={async () => {
                      try {
                        await api("/assets/health/note/" + c.symbol, {});
                        M("已记入今日复盘草稿");
                      } catch (e) {
                        M((e as Error).message);
                      }
                    }}
                  >
                    记入今日复盘
                  </button>
                  <button
                    onClick={() =>
                      select(
                        positions.find((row) => row.symbol === c.symbol) ||
                          draft,
                      )
                    }
                  >
                    调整持仓
                  </button>
                </div>
              </div>
              <dl className="health-metrics">
                {metrics.map(([k, b, a]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{compare(b, a, !!simulated)}</dd>
                  </div>
                ))}
              </dl>
              {c.trigger_reasons.map((r: string) => (
                <span className="trigger" key={r}>
                  {r}
                </span>
              ))}
              <p>
                建议止损保护价 {money(c.stop_price)}（距当前价安全垫{" "}
                {c.stop_loss_cushion_pct == null
                  ? "待核对"
                  : (c.stop_loss_cushion_pct >= 0 ? "+" : "") +
                    c.stop_loss_cushion_pct.toFixed(1) +
                    "%"}
                ）
              </p>
              <p>{c.action_hint}</p>
            </article>
          );
        })}
        {simulated && !draft.shares && (
          <p>
            {draft.name} · 清仓预览，持仓股数 {original?.shares} → 0
          </p>
        )}
      </section>
      <aside
        tabIndex={-1}
        ref={panel}
        className={"adjust-panel " + (drawer ? "open" : "")}
      >
        <div className="section-title">
          <h2>持仓快速调整</h2>
          <button className="mobile-adjust" onClick={() => Open(false)}>
            关闭
          </button>
        </div>
        <p>按账户校正持仓数量和成本，现金余额单独记账。</p>
        <fieldset disabled={busy}>
          <label>
            选择持仓账户记录
            <select
              value={draft.id || ""}
              onChange={(e) =>
                select(
                  positions.find((r) => r.id === e.target.value) || empty(),
                )
              }
            >
              <option value="">新增持仓</option>
              {positions.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} {r.symbol} · {r.account_name}
                </option>
              ))}
            </select>
          </label>
          {!draft.id &&
            ["symbol", "name"].map((k, i) => (
              <label key={k}>
                {i ? "股票名称" : "股票代码"}
                <input
                  value={draft[k]}
                  onChange={(e) => D({ ...draft, [k]: e.target.value })}
                />
              </label>
            ))}
          <label>
            持仓股数
            <input
              type="number"
              min="0"
              step="1"
              value={draft.shares ?? ""}
              onChange={(e) =>
                D({
                  ...draft,
                  shares: e.target.value === "" ? null : Number(e.target.value),
                })
              }
            />
          </label>
          <label>
            每次调整（股）
            <input
              type="number"
              min="1"
              step="1"
              value={step}
              onChange={(e) =>
                Step(Math.max(1, Math.floor(Number(e.target.value))))
              }
            />
          </label>
          <div className="toolbar">
            {[-step, step].map((n) => (
              <button
                key={n}
                onClick={() =>
                  D({ ...draft, shares: Math.max(0, draft.shares + n) })
                }
              >
                {n > 0 ? "+" : ""}
                {n}
              </button>
            ))}
            <button
              onClick={() =>
                D({ ...draft, shares: Math.floor(draft.shares / 2) })
              }
            >
              减半
            </button>
            <button onClick={() => D({ ...draft, shares: 0 })}>清仓</button>
          </div>
          <label>
            持有成本（元）
            <input
              type="number"
              min=".01"
              step=".01"
              value={draft.avg_cost ?? ""}
              onChange={(e) =>
                D({ ...draft, avg_cost: Number(e.target.value) })
              }
            />
          </label>
          <button onClick={() => select(empty())}>＋ 新增持仓</button>
        </fieldset>
        <footer>
          <label>
            <input
              type="checkbox"
              checked={sync}
              onChange={(e) => S(e.target.checked)}
            />
            同步记入今日复盘
          </label>
          <div className="toolbar">
            <button disabled={busy} onClick={reset}>
              重置预览
            </button>
            <button
              className="primary"
              disabled={busy || !simulated || !valid}
              onClick={confirmChange}
            >
              确认更新持仓
            </button>
          </div>
        </footer>
      </aside>
    </div>
  );
}
