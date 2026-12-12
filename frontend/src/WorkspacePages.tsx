import { Cable, Paperclip, RefreshCw, Save, ScanSearch, SendHorizontal, Sparkles, SquarePen, Trash2 } from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { api, Item, safeFetchJson } from "./api";
import { AlertSettings } from "./AlertBell";
import { MetricHelp } from "./MetricHelp";
import { SentimentBadge } from "./SentimentBadge";

function EventText({ item }: { item: Item }) {
  const title = String(item.title || "").trim();
  const heading = title.match(/^【[^】]+】/)?.[0] || title;
  const summary = String(item.summary || "").trim() || title;
  const body = summary.startsWith(heading) ? summary.slice(heading.length).trimStart() : summary;
  return (
    <>
      <h3>{heading}</h3>
      {body && <p>{body}</p>}
    </>
  );
}

export function Market() {
  const [view, V] = useState(false),
    [o, O] = useState<Item>(),
    [rows, R] = useState<Item[]>([]),
    [selected, S] = useState(""),
    [report, A] = useState<Item>(),
    [pending, setPending] = useState(""),
    [err, E] = useState("");
  const busy = Boolean(pending);
  const item = rows.find((x) => x.id === selected) || rows[0],
    go = useNavigate();
  useEffect(() => {
    api("/market/overview")
      .then(O)
      .catch((e) => E(e.message));
  }, []);
  useEffect(() => {
    if (view && !rows.length)
      api("/market/flash-news")
        .then(R)
        .catch((e) => E(e.message));
  }, [view]);
  function pick(id: string) {
    S(id);
    A(undefined);
  }
  async function action(which: string) {
    setPending(which);
    E("");
    try {
      if (which === "event") {
        const ids = await api("/skills/mounted");
        A(
          await api("/market/flash-news/analyze", {
            id: item.id,
            skills: ids.enabled,
          }),
        );
      } else {
        O(await api("/market/" + which, {}));
        if (which === "refresh") {
          R(await api("/market/flash-news"));
          pick("");
        }
      }
    } catch (e) {
      E((e as Error).message);
    } finally {
      setPending("");
    }
  }
  return (
    <>
      <div className="section-title">
        <h1>市场总览</h1>
        <div className="toolbar">
          <small>
            {o?.cached_at?.replace("T", " ")}　
            {
              ({ fresh: "新鲜", stale: "已过期", missing: "缺少缓存" } as Item)[
                o?.status || ""
              ]
            }
          </small>
          <button aria-busy={pending === "refresh"} disabled={busy} onClick={() => action("refresh")}>
            <RefreshCw aria-hidden="true" />
            {pending === "refresh" ? "正在刷新…" : "刷新行情与快讯"}
          </button>
          <button
            className="primary"
            disabled={busy}
            onClick={() => action("analyze")}
          >
            <Sparkles aria-hidden="true" />
            {pending === "analyze" ? "正在研判…" : "AI 盘面研判"}
          </button>
        </div>
      </div>
      <div className="toolbar tab-strip">
        {["盘面与热门", "快讯与事件地图"].map((v, i) => (
          <button key={v} aria-pressed={view === !!i} onClick={() => V(!!i)}>
            {v}
          </button>
        ))}
      </div>
      {err && <p role="alert">{err}</p>}
      {!view && !o && !err && <p role="status">正在读取市场概览…</p>}
      {!view && o && (
        <>
          <div className="index-strip">
            {["上证指数", "深证成指", "创业板指", "科创50"].map((n) => {
              const q = o.indices.find((r: Item) => r.name === n);
              return (
                <article key={n}>
                  <span className="index-name">{n}</span>
                  <strong>{q?.price ?? "—"}</strong>
                  <small className={q?.change_pct > 0 ? "gain" : q?.change_pct < 0 ? "loss" : ""}>
                    {q ? q.change_pct + "%" : "待刷新"}
                  </small>
                </article>
              );
            })}
          </div>
          <section>
            <div className="section-title">
              <div className="toolbar">
                {["早盘前瞻", "盘中快评", "收盘复盘"].map((t, i) => {
                  const s = ["pre_market", "intraday", "post_market"][i];
                  return (
                    <button
                      key={t}
                      aria-pressed={o.session === s}
                      onClick={() =>
                        api("/market/overview?session=" + s).then(O)
                      }
                    >
                      {t}
                    </button>
                  );
                })}
              </div>
              <small>
                {o.breadth.scope}　上涨 {o.breadth.up} · 下跌 {o.breadth.down} ·
                平盘 {o.breadth.flat}
              </small>
            </div>
            <p>{o.brief}</p>
          </section>
          <div className="cols">
            <section>
              <h2>热门个股</h2>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>名称</th>
                      <th>代码</th>
                      <th>现价</th>
                      <th>涨跌幅</th>
                    </tr>
                  </thead>
                  <tbody>
                    {o.hot_stocks.map((r: Item) => (
                      <tr
                        key={r.code}
                        onClick={() => go("/stock/" + r.code.slice(-6))}
                      >
                        <td>
                          <Link to={"/stock/" + r.code.slice(-6)}>
                            {r.name}
                          </Link>
                        </td>
                        <td>{r.code}</td>
                        <td>{r.price}</td>
                        <td className={r.change_pct > 0 ? "gain" : r.change_pct < 0 ? "loss" : ""}>
                          {r.change_pct}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
            <section>
              <h2>盘面总览与风险警示</h2>
              <p>{o.analysis.market_summary}</p>
              <p>{o.analysis.index_commentary}</p>
              {o.analysis.risk_warnings?.map((v: string) => (
                <p key={v}>{v}</p>
              ))}
            </section>
          </div>
        </>
      )}
      {view && (
        <div className="three">
          <section>
            <h2>市场快讯</h2>
            <div className="scroll flash-list">
              {rows.map((r) => (
                <button
                  className="flash"
                  aria-pressed={r.id === item?.id}
                  key={r.id}
                  onClick={() => pick(r.id)}
                >
                  <span className="flash-meta">
                    <small>{r.source} · {r.time}</small>
                    <SentimentBadge item={r} />
                  </span>
                  <span className="flash-summary">{r.title || r.summary}</span>
                </button>
              ))}
            </div>
          </section>
          <section>
            <h2>事件地图</h2>
            <div className="map">
              {Object.entries({
                macro: ["宏观与利率", "#936020"],
                industry: ["行业与公司", "#A65B3F"],
                flow: ["市场与资金", "#28694f"],
                strategy: ["量化策略", "#4B6B8A"],
              }).map(([theme, [name, color]]) => (
                <div className="quadrant" key={theme}>
                  <small>{name}</small>
                  <div>
                    {rows.map(
                      (r, i) =>
                        r.theme === theme && (
                          <button
                            key={r.id}
                            title={r.title}
                            aria-pressed={item?.id === r.id}
                            style={{ backgroundColor: color }}
                            onClick={() => pick(r.id)}
                          >
                            {i + 1}
                          </button>
                        ),
                    )}
                  </div>
                </div>
              ))}
            </div>
          </section>
          <section>
            <h2>事件研判</h2>
            {item ? (
              <>
                <EventText item={item} />
                <p>
                  <a href={item.url} target="_blank" rel="noreferrer">
                    {item.source}原文
                  </a>
                </p>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() => action("event")}
                >
                  <ScanSearch aria-hidden="true" />
                  {pending === "event" ? "正在研判事件…" : "AI 研判该事件"}
                </button>
                {report && (
                  <>
                    <p>
                      {report.report} {report.refs.join(" · ")}
                    </p>
                    {Object.entries(report.related).map(([k, n]) => (
                      <Link key={k} to={"/stock/" + k}>
                        {String(n)} {k}　
                      </Link>
                    ))}
                  </>
                )}
              </>
            ) : (
              <p>正在获取公开快讯…</p>
            )}
          </section>
        </div>
      )}
    </>
  );
}

export function Chat() {
  const loc = useLocation(),
    [chip, C] = useState<Item | undefined>(loc.state?.stock),
    [rows, R] = useState<Item[]>([]),
    [id, I] = useState(""),
    [text, T] = useState(""),
    [trace, H] = useState<string[]>([]),
    [busy, B] = useState(false),
    [msg, M] = useState(""),
    [draft, D] = useState<Item[]>([]);
  const current = rows.find((r) => r.id === id);
  async function load(wanted?: string) {
    const data = await api("/chat/sessions");
    R(data);
    I(wanted || data[0]?.id || "");
  }
  useEffect(() => {
    load().catch((e) => M(e.message));
  }, []);
  async function send() {
    if (!text.trim() || busy) return;
    B(true);
    H([]);
    M("");
    D([{ role: "user", content: text }]);
    let sid = id;
    try {
      if (!sid) sid = (await api("/chat/sessions", {})).id;
      const resp = await fetch("/api/v1/chat/sessions/" + sid + "/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          content: text,
          attached_context: chip
            ? { type: "stock_fact_pack", symbol: chip.symbol }
            : undefined,
        }),
      });
      if (!resp.ok || !resp.body) throw Error("对话请求失败");
      const reader = resp.body.pipeThrough(new TextDecoderStream()).getReader();
      let buf = "";
      for (;;) {
        const chunk = await reader.read();
        if (chunk.done) break;
        buf += chunk.value;
        let pos;
        while ((pos = buf.indexOf("\n\n")) >= 0) {
          const event = JSON.parse(buf.slice(0, pos).slice(6));
          buf = buf.slice(pos + 2);
          if (event.type.startsWith("tool_")) H((old) => [...old, event.text]);
          if (event.type === "error") throw Error(event.text);
          if (event.type === "assistant_delta")
            D((old) => [
              old[0],
              {
                role: "assistant",
                content: (old[1]?.content || "") + event.text,
              },
            ]);
        }
      }
      await load(sid);
      T("");
    } catch (e) {
      M((e as Error).message);
    } finally {
      D([]);
      B(false);
    }
  }
  return (
    <>
      <h1>研究对话</h1>
      <div className="chatgrid">
        <section>
          <h2>历史会话</h2>
          <button
            disabled={busy}
            onClick={async () => load((await api("/chat/sessions", {})).id)}
          >
            <SquarePen aria-hidden="true" />
            新建对话
          </button>
          <div className="stack">
            {rows.map((r) => (
              <button
                key={r.id}
                disabled={busy}
                aria-pressed={r.id === id}
                onClick={() => {
                  I(r.id);
                  H([]);
                  M("");
                }}
              >
                {r.title === "新对话"
                  ? "新对话 · " +
                    (r.created_at || r.updated_at || r.id)
                      .replace("T", " ")
                      .slice(5, 19)
                  : r.title}
              </button>
            ))}
          </div>
          {id && (
            <button className="danger"
              disabled={busy}
              onClick={async () => {
                if (confirm("删除当前会话？")) {
                  await api("/chat/sessions/" + id, undefined, "DELETE");
                  load();
                }
              }}
            >
              <Trash2 aria-hidden="true" />
              删除当前会话
            </button>
          )}
        </section>
        <section>
          <h2>{current?.title || "新对话"}</h2>
          <div className="messages">
            {[...(current?.messages || []), ...draft].map((m, i) => (
              <article key={i} data-role={m.role}>
                <small>{m.role === "user" ? "你" : "QuantAgent"}</small>
                <div className="markdown">
                  <Markdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      table: ({children}) => (
                        <div className="answer-table" role="region" aria-label="分析数据表" tabIndex={0}>
                          <table>{children}</table>
                        </div>
                      ),
                    }}
                    allowedElements={[
                      "table", "thead", "tbody", "tr", "th", "td", "del",
                      "p",
                      "strong",
                      "em",
                      "ol",
                      "ul",
                      "li",
                      "br",
                      "code",
                      "pre",
                      "blockquote",
                      "h1",
                      "h2",
                      "h3",
                    ]}
                    unwrapDisallowed
                  >
                    {m.content}
                  </Markdown>
                </div>
              </article>
            ))}
          </div>
          {chip && (
            <>
              <button onClick={() => C(undefined)}>
                <Paperclip aria-hidden="true" />
                已关联：{chip.name} {chip.symbol} · 实时事实包与持仓 ×
              </button>
              <div className="toolbar">
                {[
                  "按我的持仓算分批加仓方案",
                  "对比行业龙头",
                  "结合金融书籍评估当前形态",
                ].map((v) => (
                  <button key={v} onClick={() => T(v)}>
                    {v}
                  </button>
                ))}
              </div>
            </>
          )}
          <textarea
            aria-label="研究问题"
            placeholder="输入你的研究问题"
            value={text}
            onChange={(e) => T(e.target.value)}
          />
          <button
            className="primary"
            disabled={busy || !text.trim()}
            onClick={send}
          >
            <SendHorizontal aria-hidden="true" />
            发送
          </button>
          {msg && (
            <p role="alert">
              {msg}{" "}
              {/模型|LLM/i.test(msg) && (
                <Link to="/settings">去配置模型 →</Link>
              )}
            </p>
          )}
        </section>
        <section>
          <h2>分析过程</h2>
          {trace.map((v, i) => (
            <p key={i}>{v}</p>
          ))}
        </section>
      </div>
    </>
  );
}

const skillLabels: Record<string, { name: string; description: string }> = {
  "source-pages": {
    name: "定位公告原文",
    description: "标出引用内容来自哪份公告、哪一页，方便回到原文核对。",
  },
  "event-paths": {
    name: "分析事件影响",
    description: "沿着已有证据，梳理一条消息可能影响哪些行业和公司。",
  },
  "time-boundary": {
    name: "检查回测数据时点",
    description: "检查回测有没有提前用到当时尚未公布的数据，例如下个月才发布的财报。",
  },
  "risk-budget": {
    name: "核对账户风险预算",
    description: "核对可用现金、单笔风险和单只股票的仓位是否超出预算。",
  },
};

const maintenanceActions = [
  {
    label: "同步全市场证券库",
    run: async () => {
      const data = await api("/finance/market/sync-securities", {});
      const total = data.total_count.toLocaleString("zh-CN");
      if (data.status !== "live" || !data.synced_count) {
        return { warning: true, text: `证券来源暂不可用，本次未更新。已保留本地证券库，共 ${total} 只。` };
      }
      return { text: `已同步 ${data.synced_count.toLocaleString("zh-CN")} 只证券，本地共 ${total} 只。` };
    },
  },
  {
    label: "刷新本地缓存",
    run: async () => {
      const data = await api("/market/refresh", {});
      const indices = data.indices.length;
      const stocks = data.hot_stocks.length;
      const warning = !indices || !stocks || data.status !== "fresh";
      const counts = `当前缓存包含 ${indices} 个指数、${stocks} 只热门股。`;
      return { warning, text: warning ? counts + "行情缺失或已过期，请稍后重试。" : counts };
    },
  },
  {
    label: "检查运行环境",
    run: async () => {
      const data = await api("/system/status");
      return data.worker_active
        ? { text: "后台任务服务正在运行。" }
        : { warning: true, text: "后台任务服务未运行，排队任务可能无法执行。" };
    },
  },
];

export function Settings() {
  const [cfg, C] = useState<Item>(),
    [skills, S] = useState<Item>(),
    [catalog, L] = useState<Item[]>([]),
    [msg, M] = useState(""),
    [busy, B] = useState(false);
  const [maintenance, setMaintenance] = useState<{ text: string; warning?: boolean }>();
  async function maintain(action: typeof maintenanceActions[number]) {
    B(true);
    setMaintenance({ text: `正在${action.label}…` });
    try {
      setMaintenance(await action.run());
    } catch {
      setMaintenance({ warning: true, text: `${action.label}未能获取结果，请检查服务连接后重试。` });
    } finally {
      B(false);
    }
  }
  useEffect(() => {
    Promise.all([
      api("/settings/llm"),
      api("/skills/mounted"),
      api("/finance/skills"),
    ])
      .then(([c, s, l]) => {
        C({ ...c, llm_api_key: "" });
        S(s);
        L(Array.isArray(l) ? l : l.items || []);
      })
      .catch((e) => M(e.message));
  }, []);
  async function act(fn: () => Promise<unknown>, label: string) {
    B(true);
    try {
      await fn();
      M(label);
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  async function upload(f?: File) {
    if (!f) return;
    const data = new FormData();
    data.append("file", f);
    await act(
      async () =>
        S(
          await safeFetchJson("/api/v1/skills/upload", {
            method: "POST",
            body: data,
          }),
        ),
      "技能已上传",
    );
  }
  return (
    <>
      <h1>技能与模型配置</h1>
      {msg && <p role="status">{msg}</p>}
      <div className="cols settings-columns">
        <section className="forms">
          <h2>模型配置</h2>
          {cfg && (
            <>
              <div className="toolbar">
                {[
                  [
                    "ModelArts（华为云）",
                    "https://api.modelarts-maas.com/openai/v1",
                    "deepseek-v3",
                  ],
                  [
                    "阿里云",
                    "https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
                    "deepseek-v4.1-flash-1017",
                  ],
                  ["DeepSeek", "https://api.deepseek.com/v1", "deepseek-chat"],
                ].map(([t, u, m]) => (
                  <button
                    key={t}
                    aria-pressed={cfg.llm_base_url === u && cfg.llm_model === m}
                    onClick={() =>
                      C({
                        ...cfg,
                        llm_base_url: u,
                        llm_model: m,
                        llm_api_key: "",
                      })
                    }
                  >
                    {t}
                  </button>
                ))}
              </div>
              {[
                ["llm_base_url", "Base URL"],
                ["llm_model", "模型名称"],
                ["llm_api_key", "API Key"],
                ["max_react_steps", "最大推理步数"],
                ["temperature", "Temperature"],
              ].map(([k, t], i) => (
                <label key={k}>
                  {t}
                  <input
                    type={i === 2 ? "password" : i >= 3 ? "number" : "text"}
                    step={i === 4 ? ".05" : "1"}
                    value={cfg[k]}
                    placeholder={
                      i === 2 && cfg.configured ? "已保存，留空沿用" : ""
                    }
                    onChange={(e) =>
                      C({
                        ...cfg,
                        [k]: i >= 3 ? Number(e.target.value) : e.target.value,
                      })
                    }
                  />
                </label>
              ))}
              <div className="toolbar">
                <button
                  disabled={busy}
                  onClick={() =>
                    act(() => api("/settings/llm/test", cfg), "模型连接成功")
                  }
                >
                  <Cable aria-hidden="true" />
                  测试连接
                </button>
                <button
                  className="primary"
                  disabled={busy}
                  onClick={() =>
                    act(
                      async () =>
                        C({
                          ...(await api("/settings/llm", cfg, "PUT")),
                          llm_api_key: "",
                        }),
                      "全站配置已保存",
                    )
                  }
                >
                  <Save aria-hidden="true" />
                  保存配置
                </button>
              </div>
            </>
          )}
        </section>
        <section>
          <h2>技能中心</h2>
          {skills?.options.map((v: string) => (
            <label key={v} style={{ display: "block" }}>
              <input
                type="checkbox"
                checked={skills.enabled.includes(v)}
                onChange={(e) =>
                  act(
                    async () =>
                      S(
                        await api(
                          "/skills/mounted",
                          e.target.checked
                            ? [...skills.enabled, v]
                            : skills.enabled.filter((x: string) => x !== v),
                          "PUT",
                        ),
                      ),
                    "技能开关已保存",
                  )
                }
              />
              {v}
            </label>
          ))}
          <label
            className="skill-drop"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              upload(e.dataTransfer.files[0]);
            }}
          >
            上传或拖入 SKILL.md
            <input
              type="file"
              accept=".md"
              onChange={(e) => upload(e.target.files?.[0])}
            />
          </label>
          <h3 className="skill-rules-title">内置分析与风控规则</h3>
          <ul className="skill-rules">
            {catalog.map((skill) => {
              const label = skill.source === "builtin" ? skillLabels[skill.slug] : undefined;
              const name = label?.name ?? skill.name;
              return (
                <li key={skill.id}>
                  <strong>
                    {name}
                    <MetricHelp name={name} description={label?.description || skill.description || "暂无说明"} />
                  </strong>
                  <span className={skill.locked || skill.enabled ? "pill" : undefined}>
                    {skill.locked ? "固定启用" : skill.enabled ? "已启用" : "未启用"}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      </div>
      <section>
        <h2>数据与系统维护</h2>
        <AlertSettings />
        {maintenance && (
          <p role={maintenance.warning ? "alert" : "status"}>{maintenance.text}</p>
        )}
        <div className="toolbar">
          {maintenanceActions.map((action) => (
            <button key={action.label} disabled={busy} onClick={() => maintain(action)}>
              {action.label}
            </button>
          ))}
        </div>
      </section>
    </>
  );
}
