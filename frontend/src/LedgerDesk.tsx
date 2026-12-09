import { useState } from "react";
import { api, type Item } from "./api";
import { confirmAction } from "./DeskTools";
export const amount = (n: number) =>
  Number(n).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
export const pct = (n: number) => (n * 100).toFixed(2) + "%";
export const tone = (n: number) => (n > 0 ? "gain" : n < 0 ? "loss" : "");
export function Kpis({ row }: { row: Item }) {
  return (
    <div className="desk-kpis">
      {[
        ["总资产（元）", amount(row.total_assets), 0],
        [
          "累计盈亏",
          amount(row.total_pnl) + " / " + pct(row.total_return),
          row.total_pnl,
        ],
        [
          "当日盈亏",
          amount(row.daily_pnl) + " / " + pct(row.daily_return),
          row.daily_pnl,
        ],
        ["当前仓位", pct(row.exposure), 0],
      ].map(([label, value, n]) => (
        <div key={label}>
          <small>{label}</small>
          <strong className={tone(+n)}>{value}</strong>
        </div>
      ))}
    </div>
  );
}
export function LedgerTools({
  row,
  update,
}: {
  row: Item;
  update: (r: Item) => void;
}) {
  const [tab, T] = useState(location.search.includes("ledger=1") ? "成交" : ""),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  const root = "/finance/paper/portfolios/" + row.id;
  async function act(task: () => Promise<Item>) {
    B(true);
    E("");
    try {
      update(await task());
      T("");
    } catch (e) {
      E((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <>
      <div className="toolbar">
        <button onClick={() => T("成交")}>记一笔成交</button>
        <button
          disabled={busy}
          onClick={() => act(() => api(root + "/refresh-valuation", {}))}
        >
          刷新最新行情估值
        </button>
        <button onClick={() => T("划转")}>资金划转</button>
      </div>
      {tab && (
        <form
          className="toolbar ledger-form"
          key={tab}
          onSubmit={(e) => {
            e.preventDefault();
            const f = new FormData(e.currentTarget);
            void act(() =>
              tab === "成交"
                ? api(root + "/trades", {
                    symbol: f.get("symbol"),
                    side: f.get("side"),
                    shares: Number(f.get("shares")),
                    price: Number(f.get("price")),
                    fee: Number(f.get("fee")),
                    trade_date: f.get("date"),
                    reason_tag: f.get("tag") || "其他",
                    note: f.get("note") || "",
                    sync_to_journal: f.has("journal"),
                  })
                : api(root + "/transfers", {
                    date: f.get("date"),
                    amount:
                      Number(f.get("amount")) *
                      (f.get("direction") === "出金" ? -1 : 1),
                  }),
            );
          }}
        >
          <label>
            日期
            <input
              required
              type="date"
              name="date"
              defaultValue={new Date().toLocaleDateString("en-CA")}
            />
          </label>
          {tab === "成交" ? (
            <>
              <label>
                证券代码
                <input required name="symbol" pattern="[0-9]{6}" />
              </label>
              <label>
                方向
                <select name="side">
                  <option value="BUY">买入</option>
                  <option value="SELL">卖出</option>
                </select>
              </label>
              {[
                ["shares", "股数", "1"],
                ["price", "成交价", "0.001"],
                ["fee", "手续费", "0.01"],
              ].map(([name, label, step]) => (
                <label key={name}>
                  {label}
                  <input
                    required
                    name={name}
                    type="number"
                    min={name === "fee" ? 0 : step}
                    step={step}
                    defaultValue={name === "fee" ? 0 : undefined}
                  />
                </label>
              ))}
              <label>
                理由
                <input name="tag" />
              </label>
              <label>
                备注
                <input name="note" />
              </label>
              <label>
                <input name="journal" type="checkbox" defaultChecked />
                写入交易日志
              </label>
            </>
          ) : (
            <>
              <select name="direction" aria-label="划转方向">
                <option>入金</option>
                <option>出金</option>
              </select>
              <label>
                金额
                <input
                  required
                  min=".01"
                  step=".01"
                  name="amount"
                  type="number"
                />
              </label>
            </>
          )}
          <button disabled={busy}>保存{tab}</button>
          <button type="button" onClick={() => T("")}>
            取消
          </button>
        </form>
      )}
      <details>
        <summary>成交与资金流水 · {row.trades.length} 笔</summary>
        {[...row.trades].reverse().map((t: Item) => (
          <p key={t.id}>
            {t.day}　{t.symbol}　
            {t.kind === "TRANSFER"
              ? amount(t.amount)
              : t.kind + " " + t.shares + " 股 × " + amount(t.price)}
            　
            <button
              onClick={async () => {
                if (await confirmAction("撤销这笔记录并重算账本？"))
                  await act(() =>
                    api(root + "/trades/" + t.id, undefined, "DELETE"),
                  );
              }}
            >
              撤销
            </button>
          </p>
        ))}
      </details>
      {error && <p role="alert">{error}</p>}
    </>
  );
}
