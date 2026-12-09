import {JournalEntry} from "./ReviewJournal";
import { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  Legend,
  CartesianGrid,
} from "recharts";
import { api } from "./api";
import { incoming } from "./handoff";
import { RiskSandbox } from "./RiskSandbox";
import type { Item } from "./api";
const paper = "/finance/paper/portfolios";
export function NavChart({
  rows,
  compare = false,
}: {
  rows: Item[];
  compare?: boolean;
}) {
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={rows} margin={{left:4,right:16,top:10,bottom:8}}>
        <CartesianGrid vertical={false} stroke="#324046" />
        <XAxis dataKey="date" minTickGap={40} tickMargin={10} padding={{left:18,right:12}} tickFormatter={v=>String(v).slice(5)}/>
        <YAxis
          width={58}
          domain={["auto", "auto"]}
          tickFormatter={(v) => Number(v).toFixed(3)}
        />
        <Tooltip formatter={(v) => Number(v).toFixed(4)} />
        <Legend />
        {compare && (
          <Line
            dataKey="baseline"
            name="维持现状"
            stroke="#91aeca"
            dot={false}
          />
        )}
        <Line
          dataKey={compare ? "disciplined" : "nav"}
          name={compare ? "应用量化纪律" : "模拟净值"}
          stroke="#78d6ad"
          dot={rows.length < 3}
          isAnimationActive={false}
        />
      </LineChart>
    </ResponsiveContainer>
  );
}
export function WhatIf() {
  const [source, S] = useState("example"),
    [start, A] = useState(""),
    [end, B] = useState(""),
    [flags, F] = useState<Item>({
      apply_stop_loss: true,
      apply_news_filter: true,
      apply_rebalance: false,
    }),
    [report, R] = useState<Item>(),
    [busy, Q] = useState(false),
    [error, M] = useState("");
  useEffect(()=>{if(new URLSearchParams(location.search).get("playbook")==="discipline")void run()},[]);
  async function run() {
    Q(true);
    M("");
    try {
      R(
        await api("/finance/portfolio/what-if", {
          source,
          start: start || null,
          end: end || null,
          ...flags,
        }),
      );
    } catch (e) {
      M((e as Error).message);
    } finally {
      Q(false);
    }
  }
  return (
    <section className="panel">
      <h2>历史假设推演 What-If</h2>
      <div className="toolbar">
        <label>
          初始持仓
          <select value={source} onChange={(e) => S(e.target.value)}>
            <option value="example">内置示例持仓</option>
            <option value="personal">我的本地持仓</option>
          </select>
        </label>
        <label>
          开始日期
          <input
            type="date"
            value={start}
            onChange={(e) => A(e.target.value)}
          />
        </label>
        <label>
          结束日期
          <input type="date" value={end} onChange={(e) => B(e.target.value)} />
        </label>
      </div>
      <p>留空使用冻结包的测试期。以上一交易日收盘信号在次日开盘试算。</p>
      <div className="toolbar">
        {Object.entries({
          apply_stop_loss: "单笔止损",
          apply_news_filter: "负面公告过滤",
          apply_rebalance: "定期再平衡",
        }).map(([k, l]) => (
          <button
            key={k}
            aria-pressed={flags[k]}
            onClick={() => F({ ...flags, [k]: !flags[k] })}
          >
            {l}
          </button>
        ))}
        <button disabled={busy} onClick={run}>
          运行历史对比推演
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {report && (
        <>
          <h3>量化纪律为你带来了什么</h3>
          <p>
            最大回撤改善 {report.metrics.drawdown_improvement_pp.toFixed(2)}{" "}
            个百分点
          </p>
          <NavChart
            compare
            rows={report.baseline.map((b: Item, i: number) => ({
              ...b,
              baseline: b.nav,
              disciplined: report.disciplined[i].nav,
            }))}
          />
          <div className="table-scroll"><table>
            <thead>
              <tr>
                <th>方案</th>
                <th>区间收益</th>
                <th>最大回撤</th>
                <th>交易费用</th>
              </tr>
            </thead>
            <tbody>
              {["baseline", "disciplined"].map((k, i) => (
                <tr key={k}>
                  <td>{i ? "量化纪律" : "维持现状"}</td>
                  <td>{report.metrics[k].return_pct.toFixed(2)}%</td>
                  <td>{report.metrics[k].max_drawdown_pct.toFixed(2)}%</td>
                  <td>{report.metrics[k].fees} 元</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <details>
            <summary>关键干预（{report.key_interventions.length}）</summary>
            {report.key_interventions.map((r: Item, i: number) => (
              <p key={i}>
                {r.signal_date} 信号 → {r.date} · {r.symbol} · {r.reason} ·{" "}
                {r.shares} 股
              </p>
            ))}
          </details>
          <p>{report.disclaimer}</p>
        </>
      )}
    </section>
  );
}
export function SandboxTabs() {
  const params = new URLSearchParams(location.search);
  const [tab, T] = useState(
    params.has("paper") || params.has("workshop")
      ? "纸面交易演练场"
      : "单笔下单风控试算",
  );
  return (
    <>
      <div className="toolbar tab-strip">
        {["单笔下单风控试算", "纸面交易演练场"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => T(t)}>
            {t}
          </button>
        ))}
      </div>
      {tab === "纸面交易演练场" ? <Paper /> : <RiskSandbox />}
    </>
  );
}
function Paper() {
  const [list, L] = useState<Item[]>([]),
    [item, I] = useState<Item>(),
    [name, N] = useState("动量模拟组合"),
    [cash, C] = useState(100000),
    [busy, B] = useState(false),
    [message, M] = useState("");
  const source = new URLSearchParams(location.search).get("paper"),
    workshop = incoming();
  async function refresh() {
    const rows = await api(paper);
    L(rows);
    return rows;
  }
  useEffect(() => {
    refresh()
      .then(async (rows) => {
        if (rows.length) I(await api(paper + "/" + rows[0].id));
      })
      .catch((e) => M(e.message));
  }, []);
  async function act(f: () => Promise<Item>) {
    B(true);
    M("");
    try {
      I(await f());
      await refresh();
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="panel">
        <h2>纸面交易演练场</h2><JournalEntry/>
        <p>
          {source
            ? "已带入研究任务 " + source.slice(0, 8)
            : workshop
              ? "已带入 " + workshop.label
              : "按冻结行情逐日撮合，使用虚拟资金。"}{" "}
        </p>
        <div className="toolbar">
          <label>
            组合名称
            <input value={name} onChange={(e) => N(e.target.value)} />
          </label>
          <label>
            初始资金（元）
            <input
              type="number"
              value={cash}
              onChange={(e) => C(+e.target.value)}
            />
          </label>
          <button
            disabled={busy}
            onClick={() =>
              act(() =>
                api(paper, {
                  name,
                  initial_cash: cash,
                  source_run_id: source,
                  selection: workshop?.selection,
                  dataset_id: workshop?.dataset || null,
                }),
              )
            }
          >
            创建模拟组合
          </button>
        </div>
      </section>
      {message && <p role="alert">{message}</p>}
      {item && (
        <section className="panel">
          <div className="section-title">
            <label>
              虚拟组合
              <select
                value={item.id}
                onChange={(e) => act(() => api(paper + "/" + e.target.value))}
              >
                {list.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name}
                  </option>
                ))}
              </select>
            </label>
            <button
              disabled={busy || !item.next_date}
              onClick={() =>
                act(() =>
                  api(paper + "/" + item.id + "/step", {
                    as_of_date: item.next_date,
                  }),
                )
              }
            >
              模拟推进下一交易日
            </button>
          </div>
          <p>
            虚拟现金 {item.current_cash.toLocaleString()} 元 · 最近结算{" "}
            {item.last_run_date || "尚未开始"} · 下一交易日{" "}
            {item.next_date || "区间结束"}
          </p>
          {item.history.length > 0 && <NavChart rows={item.history} />}
          <h3>虚拟持仓</h3>
          <div className="table-scroll"><table>
            <thead>
              <tr>
                {["代码", "持股数", "T+1 可卖", "平均成本"].map((v) => (
                  <th key={v}>{v}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {item.positions.map((r: Item) => (
                <tr key={r.symbol}>
                  <td>{r.name} {r.symbol} <JournalEntry symbol={r.symbol} name={r.name} price={r.avg_cost}/></td>
                  <td>{r.shares}</td>
                  <td>{r.available_to_sell_shares}</td>
                  <td>{r.avg_cost.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table></div>
          <h3>调仓与拒单日志</h3>
          {item.orders.map((o: Item) => (
            <p key={o.id}>
              {o.signal_date} → {o.trade_date} · {o.symbol}{" "}
              {o.side === "buy" ? "买入" : "卖出"} {o.shares} 股 ·{" "}
              {
                (
                  { eligible: "通过", limited: "限量", blocked: "拒单" } as Item
                )[o.status]
              }{" "}
              · 费用 {o.fee} 元 · {o.reason}{o.reason.includes("含费用止损风险")&&"（单笔预算按当前账户权益的 1% 计算）"}
            </p>
          ))}
        </section>
      )}
    </>
  );
}
