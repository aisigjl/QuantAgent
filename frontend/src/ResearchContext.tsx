import { useEffect, useState } from "react";
import { api, Item, safeFetchJson } from "./api";

export function Knowledge({ manage = false, onUpload }: { manage?: boolean; onUpload?:(doc:Item)=>void }) {
  const [docs, D] = useState<Item[]>([]),
    [busy, B] = useState(false),
    [msg, M] = useState("");
  const load = () => api("/knowledge/docs").then(D);
  useEffect(() => {
    if (manage || onUpload) load().catch((e) => M(e.message));
  }, [manage]);
  async function upload(file?: File) {
    if (!file) return;
    B(true);
    M("");
    try {
      const data = new FormData();
      data.set("file", file);
      const r = await safeFetchJson("/api/v1/knowledge/upload", {
        method: "POST",
        body: data,
      });
      onUpload?.({...r,filename:file.name});
      M("已切分 " + r.chunks + " 段 · 已加入 RAG 检索");
      if (manage) await load();
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  async function change(d: Item, body?: Item) {
    try {
      await api("/knowledge/docs/" + d.id, body, body ? "PATCH" : "DELETE");
      await load();
    } catch (e) {
      M((e as Error).message);
    }
  }
  return (
    <section>
      {onUpload && docs.some(d=>d.enabled) && <select aria-label="挂载已有研报" value="" onChange={e=>{const doc=docs.find(d=>d.id===e.target.value);if(doc)onUpload(doc)}}><option value="">挂载已有研报</option>{docs.filter(d=>d.enabled).map(d=><option key={d.id} value={d.id}>{d.filename}</option>)}</select>}
      {manage && <h2>我的知识库（自动 RAG）</h2>}
      <label className="skill-drop">
        ＋ 上传资料入库
        <input
          type="file"
          accept=".pdf,.txt,.md,.docx,.csv"
          disabled={busy}
          onChange={(e) => {
            upload(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </label>
      {busy && <progress aria-label="正在解析并建立索引" />}
      {msg && <p role="status">{msg}</p>}
      {manage &&
        docs.map((d) => (
          <article key={d.id}>
            <b>{d.filename}</b> · {d.chunks} 段 · {d.uploaded_at.slice(0, 10)}
            <label>
              <input
                type="checkbox"
                checked={!!d.enabled}
                onChange={(e) => change(d, { enabled: e.target.checked })}
              />
              参与检索
            </label>
            {["symbol", "tags"].map((k) => (
              <label key={k}>
                {k === "symbol" ? "关联标的" : "标签"}
                <input
                  defaultValue={d[k]}
                  onBlur={(e) => {
                    if (e.target.value !== d[k])
                      change(d, { [k]: e.target.value });
                  }}
                />
              </label>
            ))}
            <button
              onClick={() => confirm("删除这份资料及其索引？") && change(d)}
            >
              删除资料
            </button>
          </article>
        ))}
    </section>
  );
}
export function SkillSelect({
  value,
  onChange,
}: {
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [options, O] = useState<string[]>([]);
  useEffect(() => {
    api("/skills/frameworks").then(O);
  }, []);
  return (
    <fieldset>
      <legend>大师视角 · 最多挂载两个</legend>
      {options.map((n) => (
        <label key={n}>
          <input
            type="checkbox"
            checked={value.includes(n)}
            disabled={!value.includes(n) && value.length >= 2}
            onChange={(e) =>
              onChange(
                e.target.checked ? [...value, n] : value.filter((x) => x !== n),
              )
            }
          />
          {n}　
        </label>
      ))}
    </fieldset>
  );
}
export function Evidence({ data }: { data?: Item }) {
  if(!data)return null;
  return (
    <details className="research-audit"><summary>🧩 技能与知识调用审计条</summary>{data.tools?.map((t:Item,i:number)=><small key={i}>{t.name} · {t.seconds.toFixed(2)}s　</small>)}
      {!!data?.checks?.length && (
        <section>
          <h3>🧩 技能规则核查卡</h3>
          {data.checks.map((c: Item) => (
            <p key={c.skill + c.rule}>
              <b>
                {c.skill} · {c.status} · {c.rule}
              </b>
              <br />
              {c.text} {c.refs.map((s: string) => "[" + s + "]").join(" ")}
            </p>
          ))}
        </section>
      )}
      {data?.sources?.map((r: Item) => (
        <details key={r.ref} id={"research-" + r.ref}>
          <summary>
            [{r.ref}] {r.source}
          </summary>
          <p>{r.excerpt}</p>
          {r.url && (
            <a href={r.url} target="_blank" rel="noreferrer">
              查看原文片段
            </a>
          )}
        </details>
      ))}
    </details>
  );
}
export function MemoryNotice({ symbol }: { symbol?: string }) {
  const [rows, R] = useState<Item[]>([]);
  useEffect(() => {
    let active = true;
    R([]);
    if (symbol)
      api("/review/memories?symbol=" + encodeURIComponent(symbol)).then(
        (v) => active && R(v),
      );
    return () => {
      active = false;
    };
  }, [symbol]);
  return (
    <>
      {rows.map((r) => (
        <p className="notice" key={r.id}>
          <b>[{r.ref}] 历史复盘记忆提醒</b>　{r.text}
        </p>
      ))}
    </>
  );
}
export function DailyReview() {
  const [notes, N] = useState<Item[]>([]);
  const [reviews, R] = useState<Item[]>([]),
    [memories, M] = useState<Item[]>([]),
    [edit, E] = useState<Item>({ text: "", symbol: "", industry: "", tag: "" }),
    [msg, Status] = useState(""),
    [busy, B] = useState(false);
  async function load() {
    const [r, m, n] = await Promise.all([
      api("/review/daily"),
      api("/review/memories"),
      api("/review/notes"),
    ]);
    R(r);
    M(m);
    N(n);
  }
  useEffect(() => {
    load().catch((e) => Status(e.message));
  }, []);
  async function act(fn: () => Promise<unknown>) {
    B(true);
    try {
      await fn();
      await load();
      Status("已保存");
    } catch (e) {
      Status((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section>
      <h2>每日智能复盘与记忆</h2>
      <button
        disabled={busy}
        className="primary"
        onClick={() => act(() => api("/review/daily", {}))}
      >
        {busy ? "处理中…" : "生成今日智能复盘"}
      </button>
      {msg && <small role="status">{msg}</small>}
      <details>
        <summary>复盘草稿与持仓调整（{notes.length}）</summary>
        {notes.map((n) => (
          <p key={n.id}>
            {n.day} · {n.text}
          </p>
        ))}
      </details>
      {reviews.map((r) => (
        <article key={r.day}>
          <h3>{r.day} 持仓复盘</h3>
          <p>{r.summary}</p>
          <p>交易纪律 · {r.discipline}</p>
          {r.holdings.map((h: Item) => (
            <p key={h.symbol}>
              {h.name} · 当日盈亏 {h.daily ?? "待核对"} · 累计浮盈{" "}
              {h.pnl ?? "待核对"} · 保护价 {h.stop ?? "待核对"}
            </p>
          ))}
          <p>明日观察 · {r.watch}</p>
          {r.lessons.map((l: Item, i: number) => (
            <p key={i}>
              {l.text}　
              <button
                disabled={busy}
                onClick={() => act(() => api("/review/memories", l))}
              >
                存入长期记忆
              </button>
            </p>
          ))}
          <button
            onClick={() => {
              const text = prompt("编辑复盘归因", r.summary);
              if (text?.trim())
                act(() => api("/review/daily/" + r.day, { text }, "PATCH"));
            }}
          >
            编辑归因
          </button>
          <button
            onClick={() =>
              confirm("删除该日复盘？") &&
              act(() => api("/review/daily/" + r.day, undefined, "DELETE"))
            }
          >
            删除复盘
          </button>
        </article>
      ))}
      <h3>长期记忆</h3>
      {["text", "symbol", "industry", "tag"].map((k, i) => (
        <label key={k}>
          {["交易教训", "股票代码", "行业", "场景标签"][i]}
          <input
            value={edit[k] || ""}
            onChange={(e) => E({ ...edit, [k]: e.target.value })}
          />
        </label>
      ))}
      <button
        disabled={!edit.text.trim() || busy}
        onClick={() =>
          act(async () => {
            await api(
              "/review/memories" + (edit.id ? "/" + edit.id : ""),
              edit,
              edit.id ? "PUT" : "POST",
            );
            E({ text: "" });
          })
        }
      >
        保存记忆
      </button>
      {memories.map((m) => (
        <p key={m.id}>
          {m.symbol} {m.industry} {m.tag} · {m.text}{" "}
          <button onClick={() => E(m)}>编辑</button>
          <button
            onClick={() =>
              confirm("删除这条记忆？") &&
              act(() => api("/review/memories/" + m.id, undefined, "DELETE"))
            }
          >
            删除
          </button>
        </p>
      ))}
    </section>
  );
}
