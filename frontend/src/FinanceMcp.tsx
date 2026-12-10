import { useEffect, useState } from "react";
import { api, type Item } from "./api";
export default function FinanceMcp() {
  const [url, U] = useState("http://127.0.0.1:8081/mcp"),
    [tools, T] = useState<Item[]>([]),
    [msg, M] = useState(""),
    [busy, B] = useState(false),
    [saved, S] = useState<Item[]>([]);
  useEffect(() => {
    api("/connections")
      .then((v) => S(v.filter((r: Item) => r.kind === "mcp")))
      .catch((e) => M(e.message));
  }, []);
  async function connect() {
    B(true);
    M("");
    T([]);
    try {
      let c = saved.find((r) => r.base_url === url);
      if (!c) {
        c = await api("/connections", {
          name: "外部金融数据 MCP",
          kind: "mcp",
          base_url: url,
          auth_type: "none",
        });
        S([...saved, c!]);
      }
      const list = await api("/connections/" + c!.id + "/discover", {});
      T(list);
      M("连接成功 · " + list.length + " 个工具");
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section className="panel">
      <h2>外部金融数据 MCP</h2>
      <label>
        Streamable HTTP 服务地址
        <input
          list="financial-mcp"
          value={url}
          onChange={(e) => U(e.target.value)}
        />
        <datalist id="financial-mcp">
          {saved.map((c) => (
            <option key={c.id} value={c.base_url} />
          ))}
        </datalist>
      </label>
      <button disabled={busy || !url} onClick={connect}>
        {busy ? "连接中…" : "连接并发现工具"}
      </button>
      <p role="status">{msg}</p>
      {tools.map((t) => (
        <p key={t.id}>
          <b>{t.remote_name}</b>　{t.description}
        </p>
      ))}
    </section>
  );
}
