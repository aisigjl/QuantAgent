import {confirmAction} from "./DeskTools";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
export function ClosingJobs() {
  const [cfg, C] = useState<Item>(),
    [logs, L] = useState<Item[]>([]),
    [busy, B] = useState(false),
    [msg, M] = useState("");
  const base = "/finance/scheduler/";
  async function refresh() {
    C(await api(base + "config"));
    L(await api(base + "runs?limit=5"));
  }
  useEffect(() => {
    if(new URLSearchParams(location.search).has("eod")){history.replaceState(null,"",location.pathname);B(true);api(base+"run-now",{}).then(refresh).catch(e=>M(e.message)).finally(()=>B(false));return}
    refresh().catch((e) => M(e.message));
  }, []);
  useEffect(()=>{if(!busy)return;const timer=setInterval(()=>{api(base+"runs?limit=5").then(L).catch(()=>{})},600);return ()=>clearInterval(timer)},[busy]);
  async function run(manual: boolean) {
    B(true);
    try {
      await api(base + "config", cfg, "PUT");
      if (manual) await api(base + "run-now", {});
      await refresh();
      M(manual ? "收盘日更已结束" : "日更配置已保存");
    } catch (e) {
      M((e as Error).message);
    } finally {
      B(false);
    }
  }
  return (
    <section className="panel" id="closing-jobs">
      <h2>自动化收盘日更</h2>
      {cfg && (
        <>
          <div className="toolbar">
            {[
              ["enabled", "启用每日任务"],
              ["sync_bars_enabled", "同步持仓与自选日线"],
              ["step_paper_enabled", "推进纸面组合"],
              ["generate_briefing_enabled", "生成收盘简报"],
            ].map(([k, l]) => (
              <label className="check-option" key={k}>
                <input
                  type="checkbox"
                  checked={cfg[k]}
                  onChange={(e) => C({ ...cfg, [k]: e.target.checked })}
                />
                {l}
              </label>
            ))}
          </div>
          <label>
            触发时间（上海时间）
            <input
              type="time"
              value={cfg.run_time_local}
              onChange={(e) => C({ ...cfg, run_time_local: e.target.value })}
            />
          </label>
          <div className="toolbar">
            <button disabled={busy} onClick={() => run(false)}>
              保存配置
            </button>
            <button disabled={busy} onClick={() => run(true)}>
              {busy ? "正在处理…" : "立即执行一次收盘日更"}
            </button>
          </div>
        </>
      )}
      <p role="status">{busy?"盘后同步进行中 · "+(["同步日线","刷新组合估值","准备调仓提示","生成收盘简报"][logs[0]?.status==="running"?logs[0]?.summary.steps?.length||0:0]):msg}</p>
      <h3>最近运行记录</h3>
      {logs.map((r) => (
        <article className="impact" key={r.id}>
          <b>
            {r.trigger_type === "manual" ? "手动执行" : "定时执行"} ·{" "}
            {
              (
                {
                  succeeded: "成功",
                  partial: "部分完成",
                  running: "执行中",
                  interrupted: "中断",
                } as Item
              )[r.status]
            }
          </b>
          <small>
            {new Date(r.started_at).toLocaleString("zh-CN")} · 同步{" "}
            {r.summary.synced_count ?? 0} 只
          </small>
          <p>跳过 {r.summary.skipped_count??0} 只　{r.summary.steps?.map((s:Item)=>({market_sync:"行情同步",portfolio_refresh:"组合估值",rebalance_plan_hint:"调仓提示"}[s.name as string]||s.name)+" "+(s.duration_ms/1000).toFixed(2)+"s").join(" · ")}</p>
          {r.summary.portfolios?.map((p: Item) => (
            <p key={p.id}>
              {p.name} · {p.date}　净值 {p.nav.toFixed(5)}（变化{" "}
              {p.change.toFixed(5)}）
            </p>
          ))}
          <p>{r.summary.headline}</p>
          {r.summary.errors?.join(" · ")}
        </article>
      ))}
    </section>
  );
}
export function WorkspaceBackup() {
  const [backup, B] = useState<Item>(),
    [preview, P] = useState<Item>(),
    [msg, M] = useState("");
  return (
    <section className="panel">
      <h2>工作空间备份与恢复</h2>
      <a href="/api/v1/finance/workspace/backup" download>
        导出工作空间 JSON
      </a>
      <label>
        选择备份文件
        <input
          type="file"
          accept=".json"
          onChange={async (e) => {
            P(undefined);
            B(undefined);
            M("");
            try {
              const file = e.target.files?.[0];
              if (!file) return;
              const body = JSON.parse(await file.text());
              const r = await api("/finance/workspace/restore", {
                mode: "merge",
                preview: true,
                backup: body,
              });
              B(body);
              P(r);
            } catch (e) {
              M((e as Error).message);
            }
          }}
        />
      </label>
      {preview && (
        <>
          <p>校验通过 · 可合并 {preview.total} 条新记录</p>
          <button
            onClick={async () => {
              try {
                if(!await confirmAction("合并备份中的工作空间记录？"))return;
                const r = await api("/finance/workspace/restore", {
                  mode: "merge",
                  backup,
                });
                M("恢复完成，新增 " + r.total + " 条记录");
                P(undefined);
              } catch (e) {
                M((e as Error).message);
              }
            }}
          >
            确认合并恢复
          </button>
        </>
      )}
      {msg && <p role="status">{msg}</p>}
    </section>
  );
}
