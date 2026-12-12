import { useEffect, useState } from "react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  Legend,
  CartesianGrid,
} from "recharts";
import { ChartTooltip } from "./ChartTooltip";
import { api } from "./api";
import type { Item } from "./api";
export function NavChart({
  rows,
  compare = false,
}: {
  rows: Item[];
  compare?: boolean;
}) {
  const values=rows.flatMap(r=>compare?[r.baseline,r.disciplined]:[r.nav]).filter(Number.isFinite);
  const min=values.length?Math.min(...values):1,max=values.length?Math.max(...values):1;
  const center=rows.length<=1&&Math.abs(min-1)<.02?1:(min+max)/2;
  const domain=rows.length<=1||max-min<.004?[center-.02,center+.02]:[min,max];
  const digits=domain[1]-domain[0]<.02?4:3;
  const ticks=Array.from(new Set(Array.from({length:5},(_,i)=>+(domain[0]+(domain[1]-domain[0])*i/4).toFixed(digits))));
  return (
    <ResponsiveContainer width="100%" height={240}>
      <LineChart data={rows} margin={{left:4,right:16,top:10,bottom:8}}>
        <CartesianGrid vertical={false} stroke="#324046" />
        <XAxis dataKey="date" minTickGap={40} tickMargin={10} padding={{left:18,right:12}} tickFormatter={v=>String(v).slice(5)}/>
        <YAxis
          width={58}
          domain={domain} ticks={ticks}
          tickFormatter={(v) => Number(v).toFixed(digits)}
        />
        <ChartTooltip content={({active,payload,label})=>active&&payload?.length?<div>{label}{payload.map(v=><div key={v.dataKey as string}>{v.name}　{Number(v.value).toFixed(4)}</div>)}{!compare&&<div>当日 {pct(payload[0].payload.daily_return||0)} · 累计 {pct(payload[0].payload.nav-1)}</div>}</div>:null}/>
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
  const [source, S] = useState("personal"),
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

import {pct} from "./LedgerDesk";
