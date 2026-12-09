import { useEffect, useRef, useState } from "react";
import type { Item } from "./api";

export function AuditDrawer({
  report,
  run,
  onClose,
}: {
  report: Item;
  run: string;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [tab, setTab] = useState("指纹与复算"),
    [notice, setNotice] = useState("");
  useEffect(() => {
    dialog.current?.showModal();
  }, []);
  async function copy(text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setNotice("已复制");
    } catch {
      setNotice("请选中文字复制");
    }
  }
  const file = "announcement-research-" + run + ".json";
  const command = ".venv/bin/python -m platform_app.finance.replay " + file;
  const ledger = Object.entries(report.stages["strategy.backtest"]).map(
    ([key, r]) => [
      key,
      { signals: (r as Item).signals, ledger: (r as Item).ledger },
    ],
  );
  const records = Object.fromEntries([
    ...ledger,
    ["账户估值与风险预算", report.stages["risk.evaluate"]],
    ["三角色引用", report.summary.roles],
  ]);
  return (
    <dialog
      className="audit"
      ref={dialog}
      onClose={onClose}
      aria-label="审计与复算详情"
    >
      <div className="section-title">
        <h2>审计与复算详情</h2>
        <button onClick={() => dialog.current?.close()}>关闭</button>
      </div>
      <div className="toolbar">
        {["指纹与复算", "策略代码", "原始账本 JSON"].map((t) => (
          <button
            key={t}
            aria-pressed={t === tab}
            onClick={() => {
              setTab(t);
              setNotice("");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {tab === "指纹与复算" && (
        <>
          <h3>本次挂载的 Skill</h3><p>{report.mounted_skills_snapshot?.map((s:Item)=>s.name+" · "+s.version_digest.slice(0,8)).join("，")||"此历史报告未记录技能快照"}</p><h3>报告 SHA-256</h3>
          <code>{report.summary.fingerprint}</code>
          {Object.entries(report.summary.stages).map(([k, v]) => (
            <p key={k}>
              <b>{k}</b>
              <br />
              <code>{String(v)}</code>
            </p>
          ))}
          <pre>{command}</pre>
          <button onClick={() => copy(command)}>复制复算命令</button>{" "}
          <a
            download={file}
            href={"/api/v1/finance/quant/runs/" + run + "/export"}
          >
            导出冻结 JSON
          </a>
        </>
      )}
      {tab === "策略代码" &&
        ["strategy.build", "strategy.backtest"].map((key) => (
          <section key={key}>
            <h3>{key}</h3>
            <pre>
              {report.study.code[key]
                ?.split(/\b(def|return|if|for|in|else|import|from|class)\b/g)
                .map((part: string, i: number) =>
                  i % 2 ? <b key={i}>{part}</b> : part,
                )}
            </pre>
          </section>
        ))}
      {tab === "原始账本 JSON" &&
        Object.entries(records).map(([k, v]) => (
          <details key={k}>
            <summary>{k}</summary>
            <button onClick={() => copy(JSON.stringify(v, null, 2))}>
              复制
            </button>
            <pre>{JSON.stringify(v, null, 2)}</pre>
          </details>
        ))}
      <p role="status">{notice}</p>
    </dialog>
  );
}
