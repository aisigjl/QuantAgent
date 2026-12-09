import {confirmAction} from "./DeskTools";
import { useEffect, useRef, useState } from "react";
import { api, type Item } from "./api";
const tags = [
  "因子信号",
  "公告或政策催化",
  "止损纪律",
  "基本面估值",
  "情绪追高",
  "其他",
];
const actions: Record<string, string> = {
  buy: "买入",
  sell: "卖出",
  hold_decision: "持有决策",
};
const percent = (n: number | null) =>
  n == null ? "待验证" : n.toFixed(2) + "%";
export function JournalEntry({
  symbol = "",
  name = "",
  price,
  done,
}: {
  symbol?: string;
  name?: string;
  price?: number;
  done?: () => void;
}) {
  const dlg = useRef<HTMLDialogElement>(null),
    [form, F] = useState<Item>({
      symbol,
      name,
      action: "buy",
      decision_date: new Date().toLocaleDateString("sv-SE"),
      entry_price: price || "",
      reason_tag: tags[0],
      note: "",
    }),
    [err, E] = useState(""),
    [busy, B] = useState(false);
  const change = (k: string, v: string) => F({ ...form, [k]: v });
  return (
    <>
      <button onClick={() => dlg.current?.showModal()}>
        {symbol ? "记复盘" : "新建复盘记录"}
      </button>
      <dialog className="audit" ref={dlg}>
        <div className="section-title">
          <h2>交易复盘记录</h2>
          <button onClick={() => dlg.current?.close()}>关闭</button>
        </div>
        {[
          ["symbol", "证券代码", "text"],
          ["name", "证券简称", "text"],
          ["decision_date", "决策日期", "date"],
          ["entry_price", "参考价格", "number"],
        ].map(([k, l, t]) => (
          <label key={k}>
            {l}
            <input
              type={t}
              value={form[k]}
              onChange={(e) => change(k, e.target.value)}
            />
          </label>
        ))}
        <label>
          决策方向
          <select
            value={form.action}
            onChange={(e) => change("action", e.target.value)}
          >
            {Object.entries(actions).map(([k, l]) => (
              <option value={k} key={k}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          决策理由
          <select
            value={form.reason_tag}
            onChange={(e) => change("reason_tag", e.target.value)}
          >
            {tags.map((l) => (
              <option key={l}>{l}</option>
            ))}
          </select>
        </label>
        <label>
          复盘笔记
          <textarea
            value={form.note}
            onChange={(e) => change("note", e.target.value)}
          />
        </label>
        <button
          disabled={busy}
          onClick={async () => {
            B(true);
            try {
              await api("/finance/journals", {
                ...form,
                entry_price: Number(form.entry_price),
              });
              dlg.current?.close();
              done?.();
            } catch (e) {
              E((e as Error).message);
            } finally {
              B(false);
            }
          }}
        >
          保存复盘
        </button>
        {err && <p>{err}</p>}
      </dialog>
    </>
  );
}
export function JournalList() {
  const [rows, R] = useState<Item[]>([]),
    [stats, S] = useState<Item[]>([]),
    [err, E] = useState("");
  async function read() {
    try {
      const [r, s] = await Promise.all([
        api("/finance/journals"),
        api("/finance/journals/stats"),
      ]);
      R(r);
      S(s);
    } catch (e) {
      E((e as Error).message);
    }
  }
  useEffect(() => {
    read();
  }, []);
  return (
    <section className="panel">
      <div className="section-title">
        <h2>交易复盘日记</h2>
        <JournalEntry done={read} />
      </div>
      <h3>按决策理由归因</h3>
      <div className="pillar-grid">
        {stats.map((s) => (
          <article key={s.reason_tag}>
            <small>
              {s.reason_tag} · {s.count} 笔
            </small>
            <strong>
              {percent(s.win_rate == null ? null : s.win_rate * 100)}
            </strong>
            <p>平均事后涨跌 {percent(s.avg_post_return_pct)}</p>
          </article>
        ))}
      </div>
      <p>胜率按已验证记录中标的上涨的比例计算。卖出后下跌记为符合预期。</p>
      {rows.map((r) => (
        <article key={r.id} className="impact">
          <b>
            {r.name}　{r.symbol}
          </b>
          　<span className="pill">{r.reason_tag}</span>
          <small>
            {r.decision_date} · {actions[r.action]} · 参考价 {r.entry_price} →{" "}
            {r.latest_price ?? "待更新"}（{r.latest_date ?? "—"}）
          </small>
          <p>
            {r.note}　事后涨跌 {percent(r.post_return_pct)} ·{" "}
            {r.met_expectation == null
              ? "待验证"
              : r.met_expectation
                ? "符合预期"
                : "偏离预期"}
          </p>
          <button
            onClick={async () => {
              if (await confirmAction("删除此条复盘记录？")) {
                await api("/finance/journals/" + r.id, undefined, "DELETE");
                await read();
              }
            }}
          >
            删除
          </button>
        </article>
      ))}
      {err && <p role="alert">{err}</p>}
    </section>
  );
}
