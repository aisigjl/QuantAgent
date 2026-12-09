import { useEffect, useState } from "react";
import type { Item } from "./api";
import { api } from "./api";
export function ResearchSkills({
  selected,
  change,
}: {
  selected: string[] | undefined;
  change: (ids: string[]) => void;
}) {
  const [items, I] = useState<Item[]>([]),
    [error, E] = useState("");
  useEffect(() => {
    let active = true;
    const refresh = () =>
      api("/finance/skills")
        .then((d) => {
          if (active) {
            I(d.items);
            E("");
          }
        })
        .catch((e) => active && E(e.message));
    void refresh();
    window.addEventListener("focus", refresh);
    return () => {
      active = false;
      window.removeEventListener("focus", refresh);
    };
  }, []);
  const ids = selected ?? items.filter((s) => s.enabled).map((s) => s.id);
  return (
    <section>
      <div className="section-title">
        <h3>本次挂载的 Skill</h3>
        <a href="/studio/integrations">管理 Skill →</a>
      </div>
      <div className="toolbar tab-strip">
        {items.map((s) => (
          <button
            key={s.id}
            aria-pressed={ids.includes(s.id)}
            disabled={s.locked}
            onClick={() =>
              change(
                ids.includes(s.id)
                  ? ids.filter((id) => id !== s.id)
                  : [...ids, s.id],
              )
            }
          >
            {s.name}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
export function Playbooks() {
  const [open, O] = useState(false);
  useEffect(()=>{if(!open)return;const close=(e:KeyboardEvent)=>{if(e.key==="Escape")O(false)};window.addEventListener("keydown",close);return ()=>window.removeEventListener("keydown",close)},[open]);
  return (
    <div className="playbooks">
      <button aria-expanded={open} onClick={() => O(!open)}>
        新手演练剧本
      </button>
      {open && (
        <div className="play-overlay" onClick={()=>O(false)}><section role="dialog" aria-label="新手演练剧本" className="panel playbook-list" onClick={e=>e.stopPropagation()}>
          {[
            [
              "research?playbook=announcement",
              "业绩公告防未来函数演练",
              "比较 3 月 14 日与 15 日的证据边界。",
            ],
            [
              "factors?playbook=lowvol",
              "打造你的第一个低波稳健因子",
              "用 10 日涨幅和 20 日波动率做一次因子体检。",
            ],
            [
              "watchlist?playbook=discipline",
              "用 What-If 感受止损纪律的价值",
              "对比示例持仓在止损和负面公告过滤下的历史净值。",
            ],
          ].map(([path, title, text]) => (
            <a key={path} href={"/studio/" + path}>
              <b>{title}</b>
              <small>{text}</small>
            </a>
          ))}
        </section></div>
      )}
    </div>
  );
}
