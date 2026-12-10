import FinanceMcp from "./FinanceMcp";
import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import type { Item } from "./api";
const url = "/finance/skills";
const stages: Record<string, string> = {
  pre_research: "研究准备",
  factor_screen: "因子筛选",
  announcement_review: "公告复核",
  risk_check: "风控检查",
};
const blank = {
  name: "",
  description: "",
  stage: "pre_research",
  instructions_md: "",
  enabled: true,
};
export function SkillCenter() {
  const [data, D] = useState<Item>(),
    [form, F] = useState<Item>(),
    [mode, M] = useState(""),
    [md, T] = useState(""),
    [message, E] = useState(""),
    [busy, B] = useState(false);
  async function refresh() {
    D(await api(url));
  }
  useEffect(() => {
    refresh().catch((e) => E(e.message));
  }, []);
  async function save(fn: () => Promise<unknown>) {
    B(true);
    E("");
    try {
      await fn();
      await refresh();
      M("");
    } catch (e) {
      const err = e as ApiError;
      E(
        Array.isArray(err.detail)
          ? err.detail.map((r) => r.field + " · " + r.reason).join("，")
          : err.message,
      );
    } finally {
      B(false);
    }
  }
  function edit(s?: Item) {
    F(s || { ...blank });
    M("edit");
    E("");
  }
  return (
    <><FinanceMcp/>
      <section className="panel">
        <div className="section-title">
          <h2>已挂载 {data?.enabled_count ?? "…"} 项技能</h2>
          <div className="toolbar">
            <button onClick={() => edit()}>新建自定义 Skill</button>
            <button
              onClick={() => {
                M("import");
                T("");
                E("");
              }}
            >
              导入 Markdown 技能
            </button>
          </div>
        </div>
        {mode === "edit" && form && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void save(() =>
                api(
                  url + (form.id ? "/" + form.id : ""),
                  Object.fromEntries(
                    Object.keys(blank).map((k) => [k, form[k]]),
                  ),
                  form.id ? "PUT" : "POST",
                ),
              );
            }}
          >
            <label>
              技能名称
              <input
                required
                maxLength={80}
                value={form.name}
                onChange={(e) => F({ ...form, name: e.target.value })}
              />
            </label>
            <label>
              一句话说明
              <input
                required
                maxLength={300}
                value={form.description}
                onChange={(e) => F({ ...form, description: e.target.value })}
              />
            </label>
            <label>
              适用环节
              <select
                value={form.stage}
                onChange={(e) => F({ ...form, stage: e.target.value })}
              >
                {Object.entries(stages).map(([k, l]) => (
                  <option key={k} value={k}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
            <label>
              规则正文
              <textarea
                required
                value={form.instructions_md}
                onChange={(e) =>
                  F({ ...form, instructions_md: e.target.value })
                }
              />
            </label>
            <button disabled={busy}>保存技能</button>{" "}
            <button type="button" onClick={() => M("")}>
              取消
            </button>
          </form>
        )}
        {mode === "import" && (
          <>
            <label>
              选择 Markdown 文件
              <input
                type="file"
                accept=".md,.markdown"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (f) T(await f.text());
                }}
              />
            </label>
            <label>
              或粘贴 Markdown
              <textarea
                placeholder={
                  "---\nname: 证据核查\ndescription: 标注每条证据\nstage: announcement_review\n---\n逐条记录原文页码。"
                }
                value={md}
                onChange={(e) => T(e.target.value)}
              />
            </label>
            <button
              disabled={busy}
              onClick={() =>
                save(() => api(url + "/import-md", { markdown: md }))
              }
            >
              确认导入
            </button>{" "}
            <button onClick={() => M("")}>取消</button>
          </>
        )}
        {message && <p role="alert">{message}</p>}
      </section>
      {["builtin", "custom"].map((source) => (
        <section key={source} className="panel">
          <h2>{source === "builtin" ? "内置核心技能" : "我的自定义技能"}</h2>
          <div className="factor-grid">
            {data?.items
              .filter((s: Item) => s.source === source)
              .map((s: Item) => (
                <article key={s.id}>
                  <small>{stages[s.stage]}</small>
                  <h3>{s.name}</h3>
                  <p>{s.description}</p>
                  <button
                    role="switch"
                    aria-label={s.name}
                    aria-checked={s.enabled}
                    disabled={busy || s.locked}
                    onClick={() =>
                      save(() =>
                        api(url + "/" + s.id, { enabled: !s.enabled }, "PUT"),
                      )
                    }
                  >
                    {s.locked ? "始终挂载" : s.enabled ? "已挂载" : "已停用"}
                  </button>
                  <details>
                    <summary>查看规则</summary>
                    <p style={{ whiteSpace: "pre-wrap" }}>
                      {s.instructions_md}
                    </p>
                    <a
                      download
                      href={"/api/v1" + url + "/" + s.id + "/export-md"}
                    >
                      导出 Markdown
                    </a>
                  </details>
                  {source === "custom" && (
                    <div className="toolbar">
                      <button
                        onClick={() => {
                          edit(s);
                          window.scrollTo(0, 0);
                        }}
                      >
                        编辑
                      </button>
                      <button
                        onClick={() =>
                          save(() => api(url + "/" + s.id, undefined, "DELETE"))
                        }
                      >
                        删除
                      </button>
                    </div>
                  )}
                </article>
              ))}
          </div>
          {source === "custom" &&
            data &&
            !data.items.some((s: Item) => s.source === source) && (
              <p>可新建或导入个人研究规则。</p>
            )}
        </section>
      ))}
      <details className="panel">
        <summary>外部消息通知（飞书 / Webhook）</summary>
        <p>规划中，暂缓接入。</p>
      </details>
    </>
  );
}
