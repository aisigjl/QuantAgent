import { Check, CheckCheck, Copy, ListChecks, ListRestart } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
const root = "/finance/rebalance-plans";
const status: Record<string, string> = {
  APPROVED: "通过",
  CLAMPED: "裁剪",
  REJECTED: "拦截",
  pending: "待执行",
  executed: "已下单",
  skipped: "已跳过",
};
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
  const ledgers = [{ id: "real_synced", name: "我的真实持仓" }],
    papers = all.filter((r) => r.portfolio_mode === "strategy_paper");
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
      <p>仅供研究与人工执行参考，非投资建议。</p>
      <div className="toolbar">
        <label>
          策略组合
          <select value={source} onChange={(e) => S(e.target.value)}>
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
            {ledgers.map((r) => (
              <option key={r.id} value={r.id}>
                {r.name}
              </option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={!source || busy} onClick={() => generate()}>
          <ListChecks aria-hidden="true" />
          生成今日调仓清单
        </button>
      </div>
      {(plans || history).length > 0 && (
        <label>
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
                {all.find((p) => p.id === r.portfolio_id)?.name} ·{" "}
                {r.id.slice(0, 6)}
              </option>
            ))}
          </select>
        </label>
      )}
      {plan && (
        <>
          <h3>
            {plan.as_of_date}　
            {all.find((r) => r.id === plan.portfolio_id)?.name ??
              "多 Agent 协作研究"}
          </h3>
          <div className="toolbar">
            {Object.keys(plan.summary).map((k) => (
              <span className="pill" key={k}>
                {status[k]} {plan.summary[k]}
              </span>
            ))}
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
          {plan.items.map((r: Item) => (
            <article className="impact" key={r.id}>
              <strong>
                {r.name} {r.symbol}　{r.action === "BUY" ? "买入" : "卖出"}
              </strong>
              <p>
                参考价 {r.reference_price} 元　{r.raw_shares} →{" "}
                {r.approved_shares} 股　<b>{status[r.risk_status]}</b>
              </p>
              <small>{r.risk_reason}</small>
              <div className="toolbar">
                <b>{status[r.execution_status]}</b>
                {r.execution_status !== "executed" && (
                  <>
                    <button
                      disabled={!r.approved_shares || busy}
                      onClick={() => E(r.id)}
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
                  className="toolbar"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const f = new FormData(e.currentTarget);
                    void update(r, {
                      execution_status: "executed",
                      actual_price: Number(f.get("price")),
                      actual_shares: Number(f.get("shares")),
                      fee: Number(f.get("fee")),
                      note: f.get("note"),
                      sync_to_ledger_id: f.has("sync") ? f.get("ledger") : null,
                      sync_to_journal: f.has("journal"),
                    });
                  }}
                >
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
                  <select
                    name="ledger"
                    aria-label="入账账本"
                    defaultValue={ledger || ledgers[0]?.id}
                  >
                    {ledgers.map((l) => (
                      <option key={l.id} value={l.id}>
                        {l.name}
                      </option>
                    ))}
                  </select>
                  <label>
                    <input
                      name="sync"
                      type="checkbox"
                      defaultChecked={!!ledgers.length}
                      disabled={!ledgers.length}
                    />
                    同步入账
                  </label>
                  <label>
                    <input name="journal" type="checkbox" defaultChecked />
                    写入交易日志
                  </label>
                  <button className="primary" disabled={busy}>
                    <CheckCheck aria-hidden="true" />确认已下单</button>
                </form>
              )}
            </article>
          ))}
          {plan.total === 0 && <p>当前持仓与目标仓位的差额不足一手。</p>}
        </>
      )}
      {msg && <p role="status">{msg}</p>}
    </section>
  );
}
