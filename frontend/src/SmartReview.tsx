import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { api, safeFetchJson, type Item } from "./api";
import { DailyReview } from "./ResearchContext";
import "./smart-review.css";

const tradeUrl = "/review/trades";
const notebookUrl = "/review/notebook";
const disciplines = ["按计划执行", "追高冲动", "严格止损", "止盈兑现"];
const suggestedTags = ["忌追高", "仓位过重", "拿不住好票"];
const sideName: Record<string, string> = {
  BUY: "买入",
  SELL: "卖出",
  HOLDING: "期初 / 持仓校正",
  OPENING: "期初持仓",
};
const money = (v: number | null | undefined) =>
  v == null
    ? "—"
    : v.toLocaleString("zh-CN", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      }) + " 元";
export const currentTradeTime = () =>
  new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  })
    .format(new Date())
    .replace(" ", "T");

function StockLookup({
  label,
  select,
}: {
  label: string;
  select: (item: Item) => void;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Item[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setResults([]);
    setError("");
    if (!query.trim()) return;
    const timeout = setTimeout(async () => {
      try {
        const hits = await api(
          "/finance/securities/search?q=" +
            encodeURIComponent(query.trim()) +
            "&limit=12",
        );
        if (active)
          setResults(hits.filter((s: Item) => /^\d{6}$/.test(s.symbol)));
      } catch (e) {
        if (active) setError((e as Error).message);
      }
    }, 180);
    return () => {
      active = false;
      clearTimeout(timeout);
    };
  }, [query]);
  return (
    <div className="review-lookup">
      <label>
        {label}
        <input
          value={query}
          placeholder="搜索代码、名称或拼音"
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      {error && <small role="alert">{error}</small>}
      {!!results.length && (
        <div className="review-results">
          {results.map((r) => (
            <button
              key={r.symbol}
              type="button"
              onClick={() => {
                select(r);
                setQuery("");
                setResults([]);
              }}
            >
              {r.name} {r.symbol}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function TradeEntry({ saved, positions }: { saved: (msg: string) => Promise<void>; positions: Item[] }) {
  const [account, setAccount] = useState("");
  const [stock, setStock] = useState<Item>(),
    [side, setSide] = useState("BUY");
  const [shares, setShares] = useState("100"),
    [price, setPrice] = useState(""),
    [time, setTime] = useState(currentTradeTime);
  const [commission, setCommission] = useState("0.0005"),
    [stamp, setStamp] = useState(""),
    [discipline, setDiscipline] = useState(disciplines[0]);
  const [sync, setSync] = useState(true),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState("");
  const request = useRef({ payload: "", id: "" });
  const defaultStamp =
    side === "BUY" ||
    stock?.market === "CN_ETF" ||
    stock?.name?.toUpperCase().includes("ETF")
      ? 0
      : 0.0005;
  const amount = Number(shares) * Number(price),
    rate = Number(commission) + Number(stamp || defaultStamp);
  const accounts = [...new Set(positions.filter(p => p.symbol === stock?.symbol).map(p => String(p.account_name || "个人账户")))];
  const selectedAccount = accounts.length === 1 ? accounts[0] : account;
  const valid =
    !!stock && (!sync || accounts.length < 2 || accounts.includes(selectedAccount)) &&
    Number.isSafeInteger(Number(shares)) &&
    Number(shares) > 0 &&
    Number.isFinite(amount) &&
    amount > 0 &&
    !!time &&
    !!commission &&
    Number.isFinite(rate) &&
    Number(commission) >= 0 &&
    Number(stamp || 0) >= 0;
  const payload = {
    symbol: stock?.symbol,
    side,
    shares: Number(shares),
    price: Number(price),
    trade_time: time,
    commission_rate: Number(commission),
    stamp_duty_rate: stamp === "" ? undefined : Number(stamp),
    discipline_tag: discipline,
    sync_ledger: sync,
    account_name: sync && selectedAccount ? selectedAccount : undefined,
  };
  const fingerprint = JSON.stringify(payload);
  const [preview, setPreview] = useState<{ key: string; quote: Item }>();
  const [previewError, setPreviewError] = useState("");
  useEffect(() => {
    let active = true;
    setPreviewError("");
    if (!valid) return;
    const timer = setTimeout(async () => {
      try {
        const quote = await api(tradeUrl + "/preview", JSON.parse(fingerprint));
        if (active) setPreview({ key: fingerprint, quote });
      } catch (e) {
        if (active) setPreviewError((e as Error).message);
      }
    }, 120);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [valid, fingerprint]);
  const currentQuote = preview?.key === fingerprint ? preview.quote : undefined;
  async function save() {
    if (!valid || !currentQuote || busy) return;
    setBusy(true);
    setMessage("");
    if (request.current.payload !== fingerprint)
      request.current = { payload: fingerprint, id: crypto.randomUUID() };
    try {
      const trade = await api(tradeUrl, {
        ...payload,
        client_request_id: request.current.id,
      });
      request.current = { payload: "", id: "" };
      setPrice("");
      setTime(currentTradeTime());
      await saved(
        "已保存 [" + trade.ref + "]" + (sync ? "，持仓与现金已同步" : ""),
      );
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel">
      <h2>交易录入</h2>
      <fieldset disabled={busy} className="review-fields">
        <StockLookup
          label="成交标的"
          select={(s) => {
            setStock(s);
            setAccount("");
            setStamp("");
            if (s.latest_price) setPrice(String(s.latest_price));
          }}
        />
        {stock && (
          <strong>
            {stock.name} {stock.symbol}
          </strong>
        )}
        {sync && accounts.length > 1 && (
          <label>成交账户
            <select value={account} onChange={e => setAccount(e.target.value)}>
              <option value="">请选择该笔交易的持仓账户</option>
              {accounts.map(name => <option key={name}>{name}</option>)}
            </select>
          </label>
        )}
        <div className="review-pair">
          <label>
            买卖方向
            <select
              value={side}
              onChange={(e) => {
                setSide(e.target.value);
                setStamp("");
              }}
            >
              <option value="BUY">买入</option>
              <option value="SELL">卖出</option>
            </select>
          </label>
          <label>
            成交时间
            <input
              type="datetime-local"
              value={time}
              onChange={(e) => setTime(e.target.value)}
            />
          </label>
        </div>
        <div className="review-pair">
          <label>
            成交价（元）
            <input
              type="number"
              min="0"
              step="any"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
            />
          </label>
          <label>
            成交股数
            <input
              type="number"
              min="1"
              step="100"
              value={shares}
              onChange={(e) => setShares(e.target.value)}
            />
          </label>
        </div>
        <label>
          执行纪律标签
          <select
            value={discipline}
            onChange={(e) => setDiscipline(e.target.value)}
          >
            {disciplines.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
        </label>
        <details>
          <summary>佣金与印花税率</summary>
          <div className="review-pair">
            <label>
              交易佣金率
              <input
                type="number"
                min="0"
                step="0.0001"
                value={commission}
                onChange={(e) => setCommission(e.target.value)}
              />
            </label>
            <label>
              印花税率
              <input
                type="number"
                min="0"
                step="0.0001"
                placeholder={String(defaultStamp)}
                value={stamp}
                onChange={(e) => setStamp(e.target.value)}
              />
            </label>
          </div>
        </details>
        <p>
          本笔税费 <b>{money(currentQuote?.total_fee)}</b> ·{" "}
          {side === "BUY" ? "应付" : "应收"}{" "}
          {money(
            currentQuote == null ? null : Math.abs(currentQuote.cash_delta),
          )}
        </p>
        {previewError && <p role="alert">{previewError}</p>}
        <label className="review-check">
          <input
            type="checkbox"
            checked={sync}
            onChange={(e) => setSync(e.target.checked)}
          />
          同步更新唯一实盘账本
        </label>
        <button
          type="button"
          className="primary"
          disabled={!valid || !currentQuote || busy}
          onClick={save}
        >
          {busy ? "正在保存…" : "保存成交记录"}
        </button>
      </fieldset>
      {message && <p role="alert">{message}</p>}
    </section>
  );
}

type NoteForm = {
  id?: string;
  title: string;
  symbols: string[];
  trade_ids: number[];
  tags: string[];
  content: string;
};
const blankNote = (): NoteForm => ({
  title: "",
  symbols: [],
  trade_ids: [],
  tags: [],
  content: "",
});
function toggle<T>(items: T[], item: T) {
  return items.includes(item)
    ? items.filter((v) => v !== item)
    : [...items, item];
}

export function SmartReview({
  refresh,
  positions,
}: {
  refresh: () => Promise<void>;
  positions: Item[];
}) {
  const floating = new Map<string, number | null>();
  const holdingKey = (row: Item) => JSON.stringify([row.symbol, row.account_name || "个人账户"]);
  for (const row of positions) {
    const current = floating.get(holdingKey(row));
    floating.set(
      holdingKey(row),
      row.unrealized_pnl == null || current === null
        ? null
        : (current ?? 0) + row.unrealized_pnl,
    );
  }
  const [trades, setTrades] = useState<Item[]>([]),
    [notes, setNotes] = useState<Item[]>([]);
  const [form, setForm] = useState<NoteForm>(blankNote),
    [tag, setTag] = useState("");
  const [filterDay, setFilterDay] = useState(""),
    [filterStock, setFilterStock] = useState(""),
    [filterTag, setFilterTag] = useState("");
  const [message, setMessage] = useState(""),
    [busy, setBusy] = useState(""),
    [syncCsv, setSyncCsv] = useState(true);
  const [question, setQuestion] = useState(
      "总结我近 30 天亏损交易的共同行为模式",
    ),
    [diagnosis, setDiagnosis] = useState<Item>();
  const noteTitle = useRef<HTMLInputElement>(null);
  const filePicker = useRef<HTMLInputElement>(null);
  async function reload() {
    const [recent, history] = await Promise.all([
      api(tradeUrl),
      api(notebookUrl),
    ]);
    setTrades(recent);
    setNotes(history);
  }
  useEffect(() => {
    reload().catch((e) => setMessage(e.message));
  }, []);
  async function saved(msg: string) {
    await Promise.all([reload(), refresh()]);
    setMessage(msg);
  }
  async function perform(label: string, fn: () => Promise<void>) {
    if (busy) return;
    setMessage("");
    setBusy(label);
    try {
      await fn();
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy("");
    }
  }
  function linkTrade(t: Item) {
    setForm((prev) => ({
      ...prev,
      symbols: [...new Set([...prev.symbols, t.symbol])],
      trade_ids: [...new Set([...prev.trade_ids, t.id])],
    }));
    noteTitle.current?.focus();
  }
  async function importFile(file: File) {
    const body = new FormData();
    body.set("file", file);
    body.set("sync_ledger", String(syncCsv));
    const result = await safeFetchJson("/api/v1" + tradeUrl + "/import-csv", {
      method: "POST",
      body,
    });
    await saved(
      "已导入 " +
        result.imported +
        " 笔，跳过 " +
        result.skipped +
        " 笔重复流水",
    );
  }
  const notebookStocks = new Set(notes.flatMap((n) => n.symbols as string[]));
  const notebookTags = new Set(notes.flatMap((n) => n.tags as string[]));
  const shownNotes = notes.filter(
    (n) =>
      (!filterDay ||
        new Date(n.created_at).toLocaleDateString("sv-SE", {
          timeZone: "Asia/Shanghai",
        }) === filterDay) &&
      (!filterStock || n.symbols.includes(filterStock)) &&
      (!filterTag || n.tags.includes(filterTag)),
  );
  return (
    <div className="smart-review">
      {message && <p role="status">{message}</p>}
      <div className="review-columns">
        <div>
          <section className="panel">
            <h2>账户导入</h2>
            <div className="toolbar">
              <button
                disabled={!!busy}
                onClick={() =>
                  perform("import", async () => {
                    const r = await api(tradeUrl + "/import-account", {});
                    await saved(
                      "已导入 " +
                        r.imported +
                        " 笔，跳过 " +
                        r.skipped +
                        " 笔已有记录",
                    );
                  })
                }
              >
                导入账户持仓/流水
              </button>
              <details>
                <summary>CSV 交割单</summary>
                <p>包含证券代码、买卖方向、成交价、成交股数、交易时间。</p>
                <label className="review-check">
                  <input
                    type="checkbox"
                    checked={syncCsv}
                    onChange={(e) => setSyncCsv(e.target.checked)}
                  />
                  导入时同步实盘账本
                </label>
                <input
                  hidden
                  ref={filePicker}
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) void perform("csv", () => importFile(file));
                  }}
                />
                <button
                  disabled={!!busy}
                  onClick={() => filePicker.current?.click()}
                >
                  选择 CSV 并导入
                </button>
              </details>
            </div>
          </section>
          <TradeEntry saved={saved} positions={positions} />
          <section className="panel">
            <h2>近期成交流水</h2>
            {!trades.length && <p>尚未录入交易。</p>}
            <div className="review-scroll">
              <table className="review-trades">
                <thead>
                  <tr>
                    {["交易", "成交 / 持仓校正", "税费与盈亏", "关联笔记"].map(
                      (n) => (
                        <th key={n}>{n}</th>
                      ),
                    )}
                  </tr>
                </thead>
                <tbody>
                  {trades.map((t) => (
                    <tr key={t.id}>
                      <td>
                        <strong>
                          [{t.ref}] {t.name}
                        </strong>
                        <small>
                          {t.symbol} · {sideName[t.side] || t.side} {t.account_name && "· " + t.account_name}
                        </small>
                        <small>
                          {String(t.trade_time).replace("T", " ").slice(0, 16)}
                        </small>
                      </td>
                      <td>
                        {Number(t.shares).toLocaleString()} 股 ×{" "}
                        {money(t.price)}
                        <small>含费成本 {money(t.avg_cost)}</small>
                        <small>{t.discipline_tag}</small>
                        {t.note && <small>{t.note}</small>}
                        {["BUY", "SELL"].includes(t.side) && (
                          <details>
                            <summary>修订纪律与备注</summary>
                            <form key={JSON.stringify([t.discipline_tag, t.note])} onSubmit={e => {
                              e.preventDefault();
                              const fields = new FormData(e.currentTarget);
                              void perform("tag", async () => {
                                await api(tradeUrl + "/" + t.id, {
                                  discipline_tag: fields.get("discipline_tag"),
                                  note: fields.get("note"),
                                }, "PATCH");
                                await reload();
                                setMessage("已更新 [" + t.ref + "] 纪律与备注");
                              });
                            }}>
                              <label>纪律标签
                                <select name="discipline_tag" defaultValue={t.discipline_tag}>
                                  {[...new Set([t.discipline_tag, ...disciplines])].map(d => <option key={d}>{d}</option>)}
                                </select>
                              </label>
                              <label>交易备注
                                <textarea name="note" maxLength={1500} defaultValue={t.note || ""} />
                              </label>
                              <button type="submit" disabled={!!busy}>保存修订</button>
                            </form>
                          </details>
                        )}
                      </td>
                      <td>
                        本笔税费 {money(t.total_fee)}
                        <small>累计税费 {money(t.cumulative_fee)}</small>
                        {t.sync_ledger === 1 && (
                          <small>
                            当前持仓浮盈{" "}
                            {money(
                              floating.has(holdingKey(t))
                                ? floating.get(holdingKey(t))
                                : 0,
                            )}
                          </small>
                        )}
                        <small>已实现 {money(t.realized_pnl)}</small>
                        <small>
                          {t.sync_ledger ? "已同步账本" : "仅记流水"}
                        </small>
                      </td>
                      <td>
                        <button disabled={!!busy} onClick={() => linkTrade(t)}>
                          关联 [{t.ref}]
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
        <div>
          <section className="panel">
            <div className="section-title">
              <h2>{form.id ? "编辑复盘笔记" : "个人复盘笔记"}</h2>
              {form.id && (
                <button onClick={() => setForm(blankNote())}>新笔记</button>
              )}
            </div>
            <fieldset className="review-fields" disabled={!!busy}>
              <label>
                笔记标题
                <input
                  ref={noteTitle}
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                />
              </label>
              <StockLookup
                label="关联股票"
                select={(s) =>
                  setForm({
                    ...form,
                    symbols: [...new Set([...form.symbols, s.symbol])],
                  })
                }
              />
              <div className="toolbar">
                {form.symbols.map((s) => (
                  <button
                    key={s}
                    onClick={() =>
                      setForm({ ...form, symbols: toggle(form.symbols, s) })
                    }
                  >
                    {s} ×
                  </button>
                ))}
                {form.trade_ids.map((id) => (
                  <button
                    key={id}
                    onClick={() =>
                      setForm({
                        ...form,
                        trade_ids: toggle(form.trade_ids, id),
                      })
                    }
                  >
                    [T{id}] ×
                  </button>
                ))}
              </div>
              <label>
                反思标签
                <input
                  value={tag}
                  placeholder="自定义标签，按回车添加"
                  onChange={(e) => setTag(e.target.value)}
                  onKeyDown={(e) => {
                    if (
                      e.key === "Enter" &&
                      !e.nativeEvent.isComposing &&
                      tag.trim()
                    ) {
                      e.preventDefault();
                      setForm({
                        ...form,
                        tags: [...new Set([...form.tags, tag.trim()])],
                      });
                      setTag("");
                    }
                  }}
                />
              </label>
              <div className="toolbar">
                {[...new Set([...suggestedTags, ...form.tags])].map((t) => (
                  <button
                    aria-pressed={form.tags.includes(t)}
                    key={t}
                    onClick={() =>
                      setForm({ ...form, tags: toggle(form.tags, t) })
                    }
                  >
                    {t}
                  </button>
                ))}
              </div>
              <label>
                复盘正文（Markdown）
                <textarea
                  rows={8}
                  value={form.content}
                  onChange={(e) =>
                    setForm({ ...form, content: e.target.value })
                  }
                />
              </label>
              <div className="toolbar">
                <button
                  onClick={() =>
                    perform("draft", async () => {
                      const r = await api(notebookUrl + "/draft", {
                        symbols: form.symbols,
                        trade_ids: form.trade_ids,
                      });
                      setForm((f) => ({
                        ...f,
                        content: [f.content, r.content]
                          .filter(Boolean)
                          .join("\n\n"),
                      }));
                    })
                  }
                >
                  {busy === "draft" ? "正在起草…" : "✨ AI 生成复盘草稿"}
                </button>
                <button
                  className="primary"
                  disabled={!form.title.trim() || !form.content.trim()}
                  onClick={() =>
                    perform("note", async () => {
                      const { id, ...payload } = form;
                      await api(
                        notebookUrl + (id ? "/" + encodeURIComponent(id) : ""),
                        payload,
                        id ? "PUT" : "POST",
                      );
                      setNotes(await api(notebookUrl));
                      setForm(blankNote());
                      setTag("");
                      setMessage("笔记已保存并加入复盘记忆");
                    })
                  }
                >
                  保存复盘笔记
                </button>
              </div>
            </fieldset>
          </section>
          <section className="panel">
            <h2>笔记时间轴</h2>
            <div className="toolbar">
              <label>
                日期
                <input
                  type="date"
                  value={filterDay}
                  onChange={(e) => setFilterDay(e.target.value)}
                />
              </label>
              <label>
                股票
                <select
                  value={filterStock}
                  onChange={(e) => setFilterStock(e.target.value)}
                >
                  <option value="">全部股票</option>
                  {[...notebookStocks].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </select>
              </label>
              <label>
                标签
                <select
                  value={filterTag}
                  onChange={(e) => setFilterTag(e.target.value)}
                >
                  <option value="">全部标签</option>
                  {[...notebookTags].map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </label>
            </div>
            {shownNotes.map((n) => (
              <article className="review-note" key={n.id}>
                <h3>
                  [{n.ref}] {n.title}
                </h3>
                <small>
                  {new Date(n.created_at).toLocaleDateString("zh-CN", {
                    timeZone: "Asia/Shanghai",
                  })}{" "}
                  ·{" "}
                  {[
                    ...n.symbols,
                    ...n.trade_ids.map((id: number) => "[T" + id + "]"),
                    ...n.tags,
                  ].join(" · ")}
                </small>
                <Markdown remarkPlugins={[remarkGfm]}>{n.content}</Markdown>
                <button
                  disabled={!!busy}
                  onClick={() => {
                    setForm({
                      id: String(n.id),
                      title: n.title,
                      symbols: n.symbols,
                      trade_ids: n.trade_ids,
                      tags: n.tags,
                      content: n.content,
                    });
                    noteTitle.current?.focus();
                  }}
                >
                  编辑笔记
                </button>
              </article>
            ))}
            {!shownNotes.length && <p>没有符合条件的复盘笔记。</p>}
          </section>
          <section className="panel">
            <h2>历史纪律诊断</h2>
            <label>
              诊断问题
              <textarea
                rows={2}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
              />
            </label>
            <button
              disabled={!!busy || !question.trim()}
              onClick={() =>
                perform("diagnose", async () =>
                  setDiagnosis(
                    await api(notebookUrl + "/diagnose", {
                      question,
                      days: 30,
                    }),
                  ),
                )
              }
            >
              {busy === "diagnose" ? "正在分析…" : "诊断近 30 天交易纪律"}
            </button>
            {diagnosis && (
              <>
                <Markdown remarkPlugins={[remarkGfm]}>
                  {diagnosis.content}
                </Markdown>
                {diagnosis.sources?.map((s: Item) => (
                  <details key={s.ref}>
                    <summary>
                      [{s.ref}] {s.source}
                    </summary>
                    <p>{s.excerpt}</p>
                  </details>
                ))}
              </>
            )}
          </section>
        </div>
      </div>
      <details className="panel">
        <summary>每日智能复盘与长期记忆</summary>
        <DailyReview />
      </details>
    </div>
  );
}
