import {RebalancePlans} from "./RebalancePlans";
import {JournalEntry} from "./ReviewJournal";
import {StockDecision} from "./StockDecision";
import { SecurityPicker } from "./MarketDesk";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, safeFetchJson } from "./api";
import type { Item } from "./api";
import { WhatIf } from "./PortfolioSim";
const root = "/finance/portfolio",
  watch = "/finance/watchlist",
  fields = ["symbol", "name", "shares", "avg_cost"],
  labels = ["代码", "名称", "股数", "平均成本"],
  currency = (v: number | null) =>
    v == null
      ? "—"
      : v.toLocaleString("zh-CN", { maximumFractionDigits: 2 }) + " 元";
const blank = () => ({ symbol: "", name: "", shares: 100, avg_cost: 10 });
function Importer({
  row,
  done,
  close,
}: {
  row?: Item;
  done: () => Promise<void>;
  close: () => void;
}) {
  const dlg = useRef<HTMLDialogElement>(null),
    [tab, T] = useState("手动录入"),
    [rows, R] = useState<Item[]>([row || blank()]),
    [msg, M] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    dlg.current?.showModal();
  }, []);
  async function action(f: () => Promise<void>) {
    B(true);
    M("");
    try {
      await f();
    } catch (e) {
      const err = e as ApiError;
      M(
        err.message +
          (Array.isArray(err.detail)
            ? err.detail.map((r) => r.field + " " + r.reason).join("，")
            : ""),
      );
    } finally {
      B(false);
    }
  }
  async function upload(file: File) {
    await action(async () => {
      let data;
      if (tab === "CSV 批量导入") {
        data = await api(root + "/import-csv", { content: await file.text() });
      } else {
        const form = new FormData();
        form.set("file", file);
        data = await safeFetchJson("/api/v1" + root + "/parse-screenshot", {
          method: "POST",
          body: form,
        });
        if (data.status === "vision_model_unavailable") {
          M(data.user_message);
          R([]);
          return;
        }
      }
      R(data.rows);
      M("请逐行核对后确认导入。");
    });
  }
  return (
    <dialog ref={dlg} className="audit" onClose={close}>
      <div className="section-title">
        <h2>{row?.quick?"记录持仓":"持仓导入"}</h2>
        <button onClick={() => dlg.current?.close()}>关闭</button>
      </div>
      <div className="toolbar">
        {!row?.quick && ["手动录入", "CSV 批量导入", "券商截图识别（Beta）"].map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            onClick={() => {
              T(t);
              R(t === "手动录入" ? [blank()] : []);
              M("");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab !== "手动录入" && (
        <>
          {tab === "CSV 批量导入" && (
            <a href={"/api/v1" + root + "/template.csv"}>下载 CSV 模板</a>
          )}
          <input
            aria-label="选择导入文件"
            type="file"
            accept={tab === "CSV 批量导入" ? ".csv" : ".png,.jpg,.jpeg,.webp"}
            onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
          />
        </>
      )}
      {rows.map((r, i) => (
        <fieldset key={i}>
          <legend>持仓 {i + 1}</legend>
          {fields.map((k, j) => (
            <label key={k}>
              {labels[j]}
              <input
                readOnly={row?.quick && j < 2}
                value={r[k] ?? ""}
                onChange={(e) =>
                  R(
                    rows.map((v, n) =>
                      n === i ? { ...v, [k]: e.target.value } : v,
                    ),
                  )
                }
              />
            </label>
          ))}
          {r.confidence != null && <p>识别置信度 {r.confidence}</p>}
        </fieldset>
      ))}
      {msg && <p role="status">{msg}</p>}
      <button
        disabled={!rows.length || busy}
        onClick={() =>
          action(async () => {
            await api(
              root + "/confirm-import",
              rows.map((r) => ({
                ...Object.fromEntries(fields.map((k) => [k, r[k]])),
                id: r.id,
                account_name: r.account_name,
              })),
            );
            await done();
            dlg.current?.close();
          })
        }
      >
        {row?.quick?"保存持仓":"确认导入"}
      </button>
    </dialog>
  );
}
export function PersonalAssets() {
  const [tab, T] = useState(new URLSearchParams(location.search).has("plans")?"每日调仓清单":new URLSearchParams(location.search).get("playbook")==="discipline"?"历史假设推演 What-If":"资产与自选"),
    [state, S] = useState<Item>(),
    [health, H] = useState<Item>(),
    [visible, V] = useState(false),
    [importing, I] = useState<Item | null>(),
    [group, G] = useState(""),
    [gname, N] = useState(""),
    [symbol, Y] = useState(""),
    [sname, U] = useState(""),
    [note, J] = useState(""),
    [edit, E] = useState(""),
    [profile, P] = useState<Item>({}),
    [message, M] = useState("");
  async function refresh() {
    const [s, h] = await Promise.all([
      api(watch),
      api(root + "/health-check", {}),
    ]);
    S(s);
    H(h);
    P(s.profile);
    G((g) =>
      s.groups.some((v: Item) => v.id === g) ? g : s.groups[0]?.id || "",
    );
  }
  useEffect(() => {
    refresh().catch((e) => M(e.message));
  }, []);
  async function action(f: () => Promise<unknown>) {
    M("");
    try {
      await f();
      await refresh();
    } catch (e) {
      M((e as Error).message);
    }
  }
  function links(t: string) {
    return (
      <>
        <JournalEntry symbol={t} name={[...(state?.positions||[]),...(state?.items||[])].find(r=>r.symbol===t)?.name}/><StockDecision symbol={t}/> <a href={"/studio/research?ticker=" + t}>研究该股</a>　
        <a href={"/studio/sandbox?ticker="+t+"&account_id=real_synced"}>风控试算</a>
      </>
    );
  }
  return (
    <>
      <div className="toolbar tab-strip">
        {["资产与自选", "每日调仓清单","历史假设推演 What-If"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => T(t)}>
            {t}
          </button>
        ))}
      </div>
      {message && <p role="alert">{message}</p>}
      {tab==="每日调仓清单"?<RebalancePlans/>:tab !== "资产与自选" ? (
        <WhatIf />
      ) : (
        state &&
        health && (
          <>
            <SecurityPicker group={group} items={state.items} position={I} refresh={refresh}/>
            <section className="panel">
              <div className="section-title">
                <h2>个人资产总览</h2>
                <span className="pill">本机本地存储 · 数据不上传云端</span>
              </div>
              <div className="stat-strip">
                {[
                  ["持仓市值", currency(health.market_value)],
                  ["可用现金", currency(health.cash)],
                  ["实时浮盈", currency(health.unrealized_pnl)],
                  ["总资产", currency(health.total_equity)],
                  [
                    "仓位集中度",
                    health.max_position_pct==null?"暂无已估值持仓":(100*health.max_position_pct).toFixed(1)+"% · "+(health.total_equity==null?"按已估值资产计算":health.concentrated?"超出上限":"未超限"),
                  ],
                ].map(([k, v]) => (
                  <div key={k}>
                    <small>{k}</small>
                    <strong>{v}</strong>
                  </div>
                ))}
              </div>
              {health.cards.length>0&&<p>行情截至 {health.date}</p>}
              <details>
                <summary>现金与个人风险预算设置</summary>
                {[
                  ["total_cash", "可用现金"],
                  ["max_single_trade_risk", "单笔风险上限（元）"],
                  ["max_single_position_pct", "单票仓位上限（0 到 1）"],
                ].map(([k, l]) => (
                  <label key={k}>
                    {l}
                    <input
                      type="number"
                      value={profile[k]}
                      onChange={(e) => P({ ...profile, [k]: +e.target.value })}
                    />
                  </label>
                ))}
                <button
                  onClick={() =>
                    action(() =>
                      api(
                        root + "/risk-profile",
                        {
                          total_cash: profile.total_cash,
                          max_single_trade_risk: profile.max_single_trade_risk,
                          max_single_position_pct:
                            profile.max_single_position_pct,
                        },
                        "PUT",
                      ),
                    )
                  }
                >
                  保存风险预算
                </button>
              </details>
            </section>
            <section className="panel">
              <div className="section-title">
                <h2>持仓明细</h2>
                <button onClick={() => I(null)}>更多导入方式 ▾</button>
              </div>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      {["标的", "股数", "平均成本","最新价","市值","浮动盈亏（元 / %）", "操作"].map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {state.positions.map((r: Item) => {const price=health.cards.find((c:Item)=>c.symbol===r.symbol)?.latest_price;return (
                      <tr key={r.id}>
                        <td>
                          {r.name} {r.symbol}
                        </td>
                        <td>{r.shares}</td>
                        <td>{r.avg_cost}</td><td>{currency(price)}</td><td>{currency(price==null?null:price*r.shares)}</td><td className={price==null?"":price>=r.avg_cost?"gain":"loss"}>{price==null?"—":currency((price-r.avg_cost)*r.shares)+" / "+((price/r.avg_cost-1)*100).toFixed(2)+"%"}</td>
                        <td>
                          {links(r.symbol)}{" "}
                          <button onClick={() => I(r)}>编辑</button>{" "}
                          <button
                            onClick={() =>
                              action(() =>
                                api(
                                  root + "/positions/" + r.id,
                                  undefined,
                                  "DELETE",
                                ),
                              )
                            }
                          >
                            删除
                          </button>
                        </td>
                      </tr>
                    )})}
                  </tbody>
                </table>
              </div>
              {!state.positions.length && (
                <p>录入或导入第一笔持仓后可查看估值与风险依据。</p>
              )}
              {importing !== undefined && (
                <Importer
                  row={importing || undefined}
                  close={() => I(undefined)}
                  done={refresh}
                />
              )}
            </section>
            <section className="panel">
              <div className="section-title">
                <h2>持仓量化体检</h2>
                <button
                  onClick={() =>
                    action(async () => {
                      V(true);
                    })
                  }
                >
                  一键持仓体检
                </button>
              </div>
              {visible && (
                <>
                  <div className="stat-strip health-kpis">
                    {[
                      [
                        "仓位集中度",
                        health.concentrated ? "超限" : "未发现超限",
                      ],
                      ["止损预算", health.budget_covered ? "已覆盖" : "需核对"],
                      ["关联公告提醒", health.event_alerts],
                    ].map(([k, v]) => (
                      <div key={k}>
                        <small>{k}</small>
                        <strong>{v}</strong>
                      </div>
                    ))}
                  </div>
                  {health.cards.map((c: Item) => (
                    <article key={c.symbol}>
                      <h3>
                        {c.name}　<span className="pill">{c.status}</span>
                      </h3>
                      <p>{c.evidence.join(" · ")}</p>
                      {c.stop_price != null && (
                        <p>参考止损保护价 {c.stop_price} 元</p>
                      )}
                      <p>
                        {Object.entries(c.factors)
                          .map(
                            ([k, v]) =>
                              (
                                ({
                                  "tech.return_20d": "20日动量",
                                  "tech.volatility_20d": "20日波动率",
                                  "news.event_impact": "公告影响",
                                }) as Item
                              )[k] +
                              " " +
                              (v == null ? (k==="news.event_impact"?"暂无关联公告":"待核对") : Number(v).toFixed(4)),
                          )
                          .join("　")}
                      </p>
                      {c.links.map((l: Item) => (
                        <a
                          key={l.page}
                          href={l.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          公告原文第 {l.page} 页　
                        </a>
                      ))}
                    </article>
                  ))}
                </>
              )}
              <p>{health.disclaimer}</p>
            </section>
            <section className="panel">
              <h2>自选股分组</h2>
              <div className="toolbar">
                {state.groups.map((g: Item) => (
                  <button
                    key={g.id}
                    aria-pressed={group === g.id}
                    onClick={() => {
                      G(g.id);
                      E("");
                    }}
                  >
                    {g.name}
                  </button>
                ))}
              </div>
              <details>
                <summary>管理分组</summary>
                <label>
                  分组名称
                  <input value={gname} onChange={(e) => N(e.target.value)} />
                </label>
                <div className="toolbar">
                  {["新增分组", "重命名分组", "删除分组"].map((l, i) => (
                    <button
                      key={l}
                      onClick={() =>
                        action(() =>
                          i === 2
                            ? api(watch + "/" + group, undefined, "DELETE")
                            : api(watch, {
                                name: gname,
                                id: i === 1 ? group : undefined,
                              }),
                        )
                      }
                    >
                      {l}
                    </button>
                  ))}
                </div>
              </details>
              <div className="toolbar">
                {[
                  [symbol, Y, "自选代码"],
                  [sname, U, "自选名称"],
                  [note, J, "备注"],
                ].map(([v, set, label]) => (
                  <label key={String(label)}>
                    {String(label)}
                    <input
                      value={String(v)}
                      onChange={(e) =>
                        (set as (s: string) => void)(e.target.value)
                      }
                    />
                  </label>
                ))}
                <button
                  onClick={() =>
                    action(async () => {
                      await api(watch, {
                        group_id: group,
                        symbol,
                        name: sname,
                        note,
                        id: edit || undefined,
                      });
                      E("");
                      Y("");
                      U("");
                      J("");
                    })
                  }
                >
                  保存自选
                </button>
              </div>
              {state.items
                .filter((r: Item) => r.group_id === group)
                .map((r: Item) => (
                  <div className="run-row" key={r.id}>
                    <div>
                      {r.name} {r.symbol}
                      <small>{r.note}</small>
                    </div>
                    {links(r.symbol)}
                    <button
                      onClick={() => {
                        E(r.id);
                        Y(r.symbol);
                        U(r.name);
                        J(r.note);
                      }}
                    >
                      编辑
                    </button>
                    <button
                      onClick={() =>
                        action(() =>
                          api(watch + "/" + r.id, undefined, "DELETE"),
                        )
                      }
                    >
                      移除
                    </button>
                  </div>
                ))}
            </section>
          </>
        )
      )}
    </>
  );
}
