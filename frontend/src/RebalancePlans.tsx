import { Check, CheckCheck, Copy, ListChecks, ListRestart } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
import "./rebalance.css";
const root = "/finance/rebalance-plans";
const status: Record<string, string> = {
  APPROVED: "通过",
  CLAMPED: "裁剪",
  REJECTED: "拦截",
  pending: "待执行",
  executed: "已下单",
  skipped: "已跳过",
};
// Individual stock plans allocate the approved total into tranches after sizing.
const isStockPlan = (plan: Item) => plan.portfolio_id?.startsWith("stock:");

export function RebalancePlans({
  plans,
  refresh,
}: { plans?: Item[]; refresh?: () => Promise<void> } = {}) {
  const [all, A] = useState<Item[]>([]),
    [source, S] = useState(""),
    [ledger, L] = useState(""),
    [plan, P] = useState<Item>(),
    [history, H] = useState<Item[]>([]),
    [edit, E] = useState(""),
    [msg, M] = useState(""),
    [busy, B] = useState(false);
  const papers = all.filter((r) => r.portfolio_mode === "strategy_paper");
  function planName(row: Item) {
    if (isStockPlan(row)) {
      return "个股分析 · " + (row.items?.[0]?.name || row.portfolio_id.slice(6));
    }
    return all.find((p) => p.id === row.portfolio_id)?.name || "多 Agent 协作研究";
  }
  const stockPlan = plan && isStockPlan(plan);
  async function load() {
    const [rows, h] = await Promise.all([
      api("/finance/paper/portfolios"),
      plans ?? api(root),
    ]);
    A(rows);
    H(h);
    const id =
      new URLSearchParams(location.search).get("portfolio") ||
      rows.find((r: Item) => r.portfolio_mode === "strategy_paper")?.id ||
      "";
    S(id);
    const lid = "real_synced";
    L(lid);
    if (location.search.includes("plans=generate") && id) {
      window.history.replaceState(null, "", "?plans=1");
      await generate(id, lid);
    } else if (h.length)
      P(
        plans
          ? h.find(
              (row: Item) =>
                row.id === new URLSearchParams(location.search).get("plan_id"),
            ) || h[0]
          : await api(
              root +
                "/" +
                (new URLSearchParams(location.search).get("plan_id") ||
                  h[0].id),
            ),
      );
  }
  useEffect(() => {
    load().catch((e) => M(e.message));
  }, []);
  async function generate(id = source, lid = ledger) {
    B(true);
    try {
      P(
        await api(root + "/generate", {
          portfolio_id: id,
          target_ledger_id: lid || null,
        }),
      );
      if (refresh) await refresh();
      else H(await api(root));
      E("");
      M("");
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  async function update(item: Item, body: Item) {
    B(true);
    try {
      P(await api(root + "/" + plan!.id + "/items/" + item.id, body, "PATCH"));
      if (refresh) await refresh();
      E("");
      M(
        body.execution_status === "executed"
          ? "已记录人工执行" +
              (body.sync_to_ledger_id ? " · 已入账" : "") +
              (body.sync_to_journal ? " · 已写入交易日志" : "")
          : "状态已更新",
      );
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section className="panel" id="rebalance-plans">
      <h2>每日调仓清单</h2>
      <p className="plan-intro">仅供研究与人工执行参考，非投资建议。</p>
      <div className="plan-filters">
        <label>
          策略组合
          <select value={source} disabled={!papers.length} onChange={(e) => S(e.target.value)}>
            {!papers.length && <option value="">暂无策略组合</option>}
            {papers.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          对比持仓
          <select value={ledger} onChange={(e) => L(e.target.value)}>
            <option value="">策略纸面持仓</option>
            <option value="real_synced">我的真实持仓</option>
          </select>
        </label>
        <button className="primary" disabled={!source || busy} onClick={() => generate()}>
          <ListChecks aria-hidden="true" />
          生成今日调仓清单
        </button>
        {(plans || history).length > 0 && (
          <label className="plan-history">
            历史清单
            <select
              value={plan?.id || ""}
              onChange={async (e) => {
                P(
                  plans
                    ? plans.find((r) => r.id === e.target.value)
                    : await api(root + "/" + e.target.value),
                );
                E("");
              }}
            >
              {(plans || history).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.as_of_date} ·{" "}
                  {planName(r)} ·{" "}
                  {r.id.slice(0, 6)}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {!papers.length && !msg && <small className="plan-hint">可在「策略与因子」完成回测后生成调仓清单。</small>}
      {plan && (
        <div className="plan-results">
          <div className="plan-summary">
            <div className="plan-overview">
              <h3><time>{plan.as_of_date}</time>{planName(plan)}</h3>
              <div className="plan-counts">
                {stockPlan ? (
                  <span className="pill" data-risk={plan.items[0]?.risk_status}>
                    {plan.summary.CLAMPED > 0 && "总量已裁剪 · "}
                    核准 {plan.items.reduce((sum: number, item: Item) => sum + item.approved_shares, 0).toLocaleString("zh-CN")} 股
                  </span>
                ) : Object.keys(plan.summary).map((k) => (
                  <span className="pill" data-risk={k} key={k}>
                    {status[k]} {plan.summary[k]}
                  </span>
                ))}
              </div>
            </div>
            <div className="plan-exports">
              <button
                onClick={async () => {
                  try {
                    const r = await fetch(
                      "/api" + "/rebalance-plans/" + plan.id + "/export",
                    );
                    await navigator.clipboard.writeText(await r.text());
                    M("Markdown 已复制");
                  } catch {
                    M("复制失败，请检查剪贴板权限");
                  }
                }}
              >
                <Copy aria-hidden="true" />
                复制 Markdown
              </button>
              <a
                href={"/api/rebalance-plans/" + plan.id + "/export?format=csv"}
                download
              >
                导出 CSV
              </a>
            </div>
          </div>
          {plan.items.map((r: Item) => (
            <article className="plan-item" key={r.id}>
              <div className="plan-stock">
                <strong>{r.name} <span>{r.symbol}</span></strong>
                <b data-side={r.action}>{r.action === "BUY" ? "买入" : "卖出"}</b>
              </div>
              <div className="plan-value"><small>参考价</small>{r.reference_price} 元</div>
              <div className="plan-value">
                <small>{stockPlan ? "核准股数" : "原始 → 核准股数"}</small>
                <span>{!stockPlan && `${r.raw_shares} → `}{r.approved_shares} 股</span>
              </div>
              <div className="plan-value plan-risk">
                {stockPlan ? (
                  <><small>执行条件</small>{r.risk_reason}</>
                ) : (
                  <><b data-risk={r.risk_status}>{status[r.risk_status]}</b><small>{r.risk_reason}</small></>
                )}
              </div>
              <div className="plan-actions">
                <b>{status[r.execution_status]}</b>
                {r.execution_status !== "executed" && (
                  <>
                    <button
                      disabled={!r.approved_shares || busy}
                      aria-expanded={edit === r.id}
                      onClick={() => E(edit === r.id ? "" : r.id)}
                    >
                      <Check aria-hidden="true" />
                      已下单
                    </button>
                    <button
                      disabled={busy}
                      onClick={() =>
                        update(r, {
                          execution_status:
                            r.execution_status === "skipped"
                              ? "pending"
                              : "skipped",
                        })
                      }
                    >
                      <ListRestart aria-hidden="true" />
                      {r.execution_status === "skipped" ? "恢复待执行" : "跳过"}
                    </button>
                  </>
                )}
              </div>
              {edit === r.id && (
                <form
                  className="plan-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    void update(r, {
                      execution_status: "executed",
                      actual_price: Number(f.get("price")),
                      actual_shares: Number(f.get("shares")),
                      fee: Number(f.get("fee")),
                      note: f.get("note"),
                      sync_to_ledger_id: f.get("sync"),
                      sync_to_journal: f.has("journal"),
                    });
                  }}
                >
                  <div className="plan-fields">
                    {[
                      ["price", "成交价", r.reference_price],
                      ["shares", "实际股数", r.approved_shares],
                      ["fee", "手续费", 0],
                    ].map(([k, label, v]) => (
                      <label key={k}>
                        {label}
                        <input
                          name={k}
                          type="number"
                          step={k === "shares" ? 1 : ".001"}
                          min={k === "shares" ? 1 : k === "fee" ? 0 : ".001"}
                          required
                          defaultValue={v}
                        />
                      </label>
                    ))}
                    <label>
                      备注
                      <input name="note" />
                    </label>
                  </div>
                  <div className="plan-options">
                    <label>
                      <input name="sync" value="real_synced" type="checkbox" defaultChecked />
                      同步入账至我的真实持仓
                    </label>
                    <label>
                      <input name="journal" type="checkbox" defaultChecked />
                      写入交易日志
                    </label>
                    <div className="plan-confirm">
                      <button type="button" disabled={busy} onClick={() => E("")}>取消</button>
                      <button className="primary" disabled={busy}>
                        <CheckCheck aria-hidden="true" />确认已下单</button>
                    </div>
                  </div>
                </form>
              )}
            </article>
          ))}
          {plan.total === 0 && <p>当前持仓与目标仓位的差额不足一手。</p>}
        </div>
      )}
      {msg && <p role="status">{msg}</p>}
    </section>
  );
}
