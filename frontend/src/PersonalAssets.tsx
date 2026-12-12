import { Activity, FolderInput, ListMinus, Pencil, Save, ShieldCheck, Trash2, X } from "lucide-react";
import { Link } from "react-router-dom";
import { RebalancePlans } from "./RebalancePlans";
import { JournalEntry } from "./ReviewJournal";
import { StockDecision } from "./StockDecision";
import { SecurityPicker } from "./MarketDesk";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, safeFetchJson } from "./api";
import type { Item } from "./api";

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
  const dlg = useRef<HTMLElement>(null),
    [tab, T] = useState("手动录入"),
    [rows, R] = useState<Item[]>([row || blank()]),
    [msg, M] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    dlg.current?.scrollIntoView({ block: "center" });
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
    <section ref={dlg} className="audit" role="region" aria-label="持仓录入">
      <div className="section-title">
        <h2>{row?.quick ? "记录持仓" : "持仓导入"}</h2>
        <button className="quiet" onClick={() => close()}>
          <X aria-hidden="true" />关闭</button>
      </div>
      <div className="toolbar">
        {!row?.quick &&
          ["手动录入", "CSV 批量导入", "券商截图识别（Beta）"].map((t) => (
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
      <button className="primary"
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
            close();
          })
        }
      >
        <Save aria-hidden="true" />
        {row?.quick ? "保存持仓" : "确认导入"}
      </button>
    </section>
  );
}
export function PersonalAssets() {
  const [tab, T] = useState(
      new URLSearchParams(location.search).has("plans")
        ? "每日调仓清单"
        : "持仓与自选",
    ),
    [state, S] = useState<Item>(),
    [health, H] = useState<Item>(),
    [visible, V] = useState(false),
    [importing, I] = useState<Item | null | undefined>(
      new URLSearchParams(location.search).has("add") ? null : undefined,
    ),
    [group, G] = useState(""),
    [gname, N] = useState(""),
    [symbol, Y] = useState(""),
    [sname, U] = useState(""),
    [note, J] = useState(""),
    [edit, E] = useState(""),
    [profile, P] = useState<Item>({}),
    [message, M] = useState("");
  async function refresh() {
    const data = await api("/assets/snapshot");
    const s = {
      plans: data.rebalance_plans,
      positions: data.holdings,
      items: data.watchlist,
      groups: data.groups,
      profile: data.profile,
    };
    const h = { ...data.health_check, ...data.summary };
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
  const [checking, check] = useState(false);
  const result = useRef<HTMLElement>(null);
  async function diagnose() {
    check(true);
    try {
      await refresh();
      V(true);
      requestAnimationFrame(() => {
        result.current?.focus({ preventScroll: true });
        result.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    } catch (e) {
      M((e as Error).message);
    } finally {
      check(false);
    }
  }
  function links(t: string, name: string) {
    return (
      <Link className="stock-action" to={"/stock/" + t} state={{ stockName: name }}>
        个股分析
      </Link>
    );
  }
  return (
    <>
      <h1>资产与复盘</h1>
      <div className="toolbar tab-strip">
        {["持仓与自选", "每日调仓清单", "一键持仓体检"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => T(t)}>
            {t}
          </button>
        ))}
      </div>
      {message && <p role="alert">{message}</p>}
      {tab === "每日调仓清单"
        ? state && <RebalancePlans plans={state.plans} refresh={refresh} />
        : state &&
          health && (
            <>
              {tab === "持仓与自选" && (
                <>
                  <SecurityPicker
                    group={group}
                    items={state.items}
                    position={I}
                    refresh={refresh}
                  />
                  <section className="panel">
                    <div className="section-title">
                      <h2>个人资产总览</h2>
                      <span className="pill">
                        本机本地存储 · 数据不上传云端
                      </span>
                    </div>
                    <div className="stat-strip">
                      {[
                        ["持仓市值", currency(health.market_value)],
                        ["可用现金", currency(health.cash)],
                        ["实时浮盈", currency(health.unrealized_pnl)],
                        ["总资产", currency(health.total_equity)],
                        [
                          "仓位集中度",
                          health.max_position_pct == null
                            ? "暂无已估值持仓"
                            : (100 * health.max_position_pct).toFixed(1) +
                              "% · " +
                              (health.total_equity == null
                                ? "按已估值资产计算"
                                : health.concentrated
                                  ? "超出上限"
                                  : "未超限"),
                        ],
                      ].map(([k, v]) => (
                        <div key={k}>
                          <small>{k}</small>
                          <strong>{v}</strong>
                        </div>
                      ))}
                    </div>
                    {health.cards.length > 0 && <p>行情截至 {health.date}</p>}
                    <details>
                      <summary>现金与个人风险预算设置</summary>
                      <div className="toolbar control-row asset-fields">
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
                              onChange={(e) =>
                                P({ ...profile, [k]: +e.target.value })
                              }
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
                                  max_single_trade_risk:
                                    profile.max_single_trade_risk,
                                  max_single_position_pct:
                                    profile.max_single_position_pct,
                                },
                                "PUT",
                              ),
                            )
                          }
                        >
                          <ShieldCheck aria-hidden="true" />
                          保存风险预算
                        </button>
                      </div>
                    </details>
                  </section>
                  <section className="panel">
                    <div className="section-title">
                      <h2>持仓明细</h2>
                      <button onClick={() => I(null)}>
                        <FolderInput aria-hidden="true" />更多导入方式</button>
                    </div>
                    <div className="table-scroll">
                      <table className="holdings">
                        <thead>
                          <tr>
                            {[
                              "标的",
                              "股数",
                              "平均成本",
                              "最新价",
                              "市值",
                              "浮动盈亏（元 / %）",
                              "操作",
                            ].map((k) => (
                              <th key={k}>{k}</th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {state.positions.map((r: Item) => {
                            const price = r.latest_price;
                            return (
                              <tr key={r.id}>
                                <td data-label="标的">
                                  {r.name} {r.symbol}
                                </td>
                                <td data-label="股数">{r.shares}</td>
                                <td data-label="平均成本">{currency(r.avg_cost)}</td>
                                <td data-label="最新价">{currency(price)}</td>
                                <td data-label="市值">
                                  {currency(r.market_value)}
                                </td>
                                <td
                                  data-label="浮动盈亏"
                                  className={
                                    price == null
                                      ? ""
                                      : price >= r.avg_cost
                                        ? "gain"
                                        : "loss"
                                  }
                                >
                                  {price == null
                                    ? "—"
                                    : currency(
                                        (price - r.avg_cost) * r.shares,
                                      ) +
                                      " / " +
                                      ((price / r.avg_cost - 1) * 100).toFixed(
                                        2,
                                      ) +
                                      "%"}
                                </td>
                                <td data-label="操作">
                                  {links(r.symbol, r.name)}{" "}
                                  <button className="quiet" onClick={() => I(r)}>
                                    <Pencil aria-hidden="true" />编辑</button>{" "}
                                  <button className="danger"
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
                                    <Trash2 aria-hidden="true" />
                                    删除
                                  </button>
                                </td>
                              </tr>
                            );
                          })}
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
                </>
              )}
              {tab === "一键持仓体检" && (
                <section
                  className={"panel " + (visible ? "health-focus" : "")}
                  tabIndex={-1}
                  ref={result}
                  id="health-results"
                >
                  <div className="section-title">
                    <h2>持仓量化体检</h2>
                    <button className="primary"
                      disabled={checking || !state.positions.length}
                      onClick={diagnose}
                    >
                      <Activity aria-hidden="true" />
                      {checking ? "体检中..." : "一键持仓体检"}
                    </button>
                  </div>
                  {!state.positions.length && (
                    <p>请先添加至少 1 只持仓股票即可生成量化体检</p>
                  )}
                  {visible && state.positions.length > 0 && (
                    <>
                      <div className="stat-strip health-kpis">
                        <div>
                          <small>仓位集中度</small>
                          <strong>
                            {health.max_position_pct == null
                              ? "暂无可用报价"
                              : "最大单票 " +
                                (100 * health.max_position_pct).toFixed(1) +
                                "% · " +
                                (health.concentrated
                                  ? "已超限"
                                  : health.total_equity == null
                                    ? "按已估值资产计算"
                                    : "未超限")}
                          </strong>
                        </div>
                        <div>
                          <small>止损预算</small>
                          <strong>{health.budget_summary}</strong>
                        </div>
                        <details>
                          <summary>
                            近 7 日关联公告 · {health.notices.length} 条
                          </summary>
                          {health.notices.map((n: Item) => (
                            <p key={n.url}>
                              <a href={n.url}>{n.title}</a>
                            </p>
                          ))}
                        </details>
                      </div>
                      {health.cards
                        .filter((c: Item) => c.shares)
                        .map((c: Item) => (
                          <article key={c.symbol}>
                            <div className="section-title">
                              <h3>
                                {c.name} · {c.status}
                              </h3>
                              <Link to={"/stock/" + c.symbol} state={{ stockName: c.name }}>
                                前往个股分析复核 →
                              </Link>
                            </div>
                            <p>
                              {["tech.return_20d", "tech.volatility_20d"]
                                .map(
                                  (k, i) =>
                                    (i ? "日均波动 " : "近 20 日涨跌 ") +
                                    (c.factors[k] == null
                                      ? "暂无行情"
                                      : (100 * c.factors[k]).toFixed(2) + "%"),
                                )
                                .join(" · ")}
                              · 持仓浮盈 {currency(c.pnl)}
                            </p>
                            <p>建议止损保护价 {currency(c.stop_price)}</p>
                          </article>
                        ))}
                    </>
                  )}
                  <p>{health.disclaimer}</p>
                </section>
              )}
              <section hidden={tab !== "持仓与自选"} className="panel">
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
                <details className="watchlist-management">
                  <summary>管理分组</summary>
                  <div className="toolbar control-row group-fields">
                    <label>
                      分组名称
                      <input value={gname} onChange={(e) => N(e.target.value)} />
                    </label>
                    <div className="toolbar">
                      {["新增分组", "重命名分组", "删除分组"].map((l, i) => (
                        <button
                          key={l}
                          className={i === 2 ? "danger" : undefined}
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
                  </div>
                </details>
                <div className="toolbar control-row asset-fields">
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
                    <Save aria-hidden="true" />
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
                      {links(r.symbol, r.name)}
                      <button className="quiet"
                        onClick={() => {
                          E(r.id);
                          Y(r.symbol);
                          U(r.name);
                          J(r.note);
                        }}
                      >
                        <Pencil aria-hidden="true" />
                        编辑
                      </button>
                      <button className="danger"
                        onClick={() =>
                          action(() =>
                            api(watch + "/" + r.id, undefined, "DELETE"),
                          )
                        }
                      >
                        <ListMinus aria-hidden="true" />
                        移除
                      </button>
                    </div>
                  ))}
              </section>
            </>
          )}
    </>
  );
}
