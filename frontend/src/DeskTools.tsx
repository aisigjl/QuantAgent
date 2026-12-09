import { useState, useEffect, useRef } from "react";
import { api, type Item } from "./api";
import { StockDecision } from "./StockDecision";

export function confirmAction(message: string): Promise<boolean> {
  const dialog = document.createElement("dialog");
  dialog.className = "panel confirm-box";
  const title = document.createElement("h3");
  title.textContent = message;
  const cancel = document.createElement("button");
  cancel.textContent = "取消";
  const yes = document.createElement("button");
  yes.textContent = "确认";
  dialog.append(title, cancel, yes);
  document.body.append(dialog);
  return new Promise((resolve) => {
    dialog.onclose = () => {
      resolve(dialog.returnValue === "yes");
      dialog.remove();
    };
    cancel.onclick = () => dialog.close();
    yes.onclick = () => dialog.close("yes");
    dialog.showModal();
  });
}
export function useDraft<T>(key: string, initial: T) {
  const [value, set] = useState<T>(() => {
    try {
      return JSON.parse(localStorage.getItem(key) || "null") ?? initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => {
    const timer = setTimeout(() => {
      if (value === undefined) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(value));
    }, 500);
    return () => clearTimeout(timer);
  }, [key, value]);
  return [value, set] as const;
}
export function Preference() {
  const [mode, set] = useState(localStorage.getItem("price-colors") || "cn");
  return (
    <section className="panel">
      <h2>界面偏好</h2>
      <label>
        涨跌配色
        <select
          value={mode}
          onChange={(e) => {
            set(e.target.value);
            localStorage.setItem("price-colors", e.target.value);
            document.documentElement.dataset.colors = e.target.value;
          }}
        >
          <option value="cn">红涨绿跌（A 股）</option>
          <option value="intl">绿涨红跌（国际惯例）</option>
        </select>
      </label>
    </section>
  );
}
const destinations = [
  ["研究工作台", "research"],
  ["策略与风控沙盒", "sandbox"],
  ["行情与宏观简报", "market"],
  ["我的资产与自选", "watchlist"],
  ["因子工坊", "factors"],
  ["每日调仓清单", "watchlist?plans=1"],
  ["设置", "settings"],
  ["执行盘后同步", "settings?eod=1"],
  ["生成今日调仓清单", "watchlist?plans=generate"],
  ["实盘记一笔", "sandbox?ledger=1"],
];
export function Commands() {
  const dialog = useRef<HTMLDialogElement>(null),
    input = useRef<HTMLInputElement>(null);
  const [q, Q] = useState(""),
    [idx, I] = useState(0),
    [stocks, S] = useState<Item[]>([]),
    [symbol, V] = useState("");
  function open() {
    V("");
    Q("");
    I(0);
    dialog.current?.showModal();
    input.current?.focus();
  }
  useEffect(() => {
    document.documentElement.dataset.colors =
      localStorage.getItem("price-colors") || "cn";
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        open();
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    let active = true;
    S([]);
    if (q.trim())
      api("/finance/securities/search?q=" + encodeURIComponent(q) + "&limit=5")
        .then((r) => {
          if (active) S(Array.isArray(r) ? r : r.items || []);
        })
        .catch(() => {});
    return () => {
      active = false;
    };
  }, [q]);
  const rows = [
    ...destinations.filter(([name]) => name.includes(q)),
    ...stocks.map((s) => [s.name + " " + s.symbol, "#" + s.symbol]),
  ];
  function select(path: string) {
    if (path.startsWith("#")) {
      dialog.current?.close();
      V(path.slice(1));
    } else location.assign("/studio/" + path);
  }
  return (
    <>
      <button onClick={open} className="command-toggle">
        快捷命令　⌘ / Ctrl K
      </button>
      <dialog
        className="command-dialog panel"
        ref={dialog}
        onClick={(e) => {
          if (e.target === dialog.current) dialog.current.close();
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            I(
              Math.max(
                0,
                Math.min(
                  rows.length - 1,
                  idx + (e.key === "ArrowDown" ? 1 : -1),
                ),
              ),
            );
          }
          if (e.key === "Enter" && e.target === input.current && rows[idx]) {
            e.preventDefault();
            select(rows[idx][1]);
          }
        }}
      >
        <h2>快捷命令</h2>
        <input
          ref={input}
          aria-label="搜索命令或股票"
          placeholder="输入页面、动作、股票代码或拼音"
          value={q}
          onChange={(e) => {
            Q(e.target.value);
            I(0);
          }}
        />
        {rows.map(([label, path], i) => (
          <button
            key={path}
            className={i === idx ? "selected" : ""}
            onClick={() => select(path)}
          >
            {label}
          </button>
        ))}
        {!rows.length && <p>没有匹配项</p>}
      </dialog>
      {symbol && <StockDecision key={symbol} symbol={symbol} initialOpen />}
    </>
  );
}
