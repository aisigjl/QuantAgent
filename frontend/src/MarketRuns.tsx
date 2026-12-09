import {RunDiff} from "./ExperimentReview";
import {JournalList} from "./ReviewJournal";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
function useData(path: string, refresh = 0) {
  const [value, setValue] = useState<any>(),
    [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setError("");
    api(path)
      .then((v) => {
        if (active) setValue(v);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [path, refresh]);
  return { value, error };
}
export function Runs() {
  const { value, error } = useData("/runs"),
    [filter, setFilter] = useState("");
  const [tab,T]=useState("研究任务"),[selected,S]=useState<string[]>([]),[compare,C]=useState<Item>(),[msg,M]=useState("");
  const status: Record<string, string> = {
    succeeded: "已完成",
    queued: "排队中",
    running: "运行中",
    failed: "失败",
    cancelled: "已取消",
    interrupted: "已中断",
  };
  return (
    <><div className="toolbar">{["研究任务","交易复盘日记"].map(t=><button key={t} aria-pressed={tab===t} onClick={()=>T(t)}>{t}</button>)}</div>{tab==="交易复盘日记"?<JournalList/>:<><section className="panel">
      {selected.length>=2&&<button onClick={async()=>{try{C(await api("/finance/runs/compare",{run_ids:selected}));requestAnimationFrame(()=>document.getElementById("run-diff")?.scrollIntoView())}catch(e){M((e as Error).message)}}}>并排对比已选任务（{selected.length}）</button>}{msg&&<p>{msg}</p>}

      <label>
        搜索任务
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="名称、状态或编号"
        />
      </label>
      {error || (!value ? "正在读取任务…" : !value.length ? "暂无任务" : "")}
      {value
        ?.filter((r: Item) =>
          (r.title + r.id + (status[r.status] || r.status)).includes(filter),
        )
        .map((r: Item) => {
          const research = ["research.announcement","research.live"].includes(r.tool_id);
          return (
            <div key={r.id} className="compare-row">{research&&r.status==="succeeded"&&<input type="checkbox" aria-label={"选择 "+r.title+" "+r.id} checked={selected.includes(r.id)} disabled={selected.length>=3&&!selected.includes(r.id)} onChange={e=>{C(undefined);S(e.target.checked?[...selected,r.id]:selected.filter(s=>s!==r.id))}}/>}<a
              className="run-row"
              key={r.id}
              href={
                research
                  ? "/studio/runs/" + r.id
                  : "/studio/?page=任务与成果&run_id=" + r.id
              }
            >
              <div>
                <b>{r.title}</b>
                <small>
                  {new Date(r.created_at).toLocaleString("zh-CN")} ·{" "}
                  {r.id.slice(0, 8)}
                </small>
              </div>
              {r.tool_id==="research.announcement" && r.status === "succeeded" && (
                <span className="pill">
                  {r.input?.source_run_id ? "冻结复算完成" : "可独立复算"}
                </span>
              )}
              <span>{status[r.status] || r.status}</span>
            </a></div>
          );
        })}
    </section>{compare&&<RunDiff items={compare.items} differences={compare.differences}/>}</>}</>
  );
}
