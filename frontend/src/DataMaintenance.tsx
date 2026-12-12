import { Activity, ChartNoAxesCombined, Database, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { api, type Item } from "./api";
import { MetricHelp } from "./MetricHelp";
import "./maintenance.css";

type Result = { value: string; detail?: string; warning?: boolean };
type Action = {
  name: string;
  label: string;
  icon: LucideIcon;
  help: string;
  read: () => Promise<Result>;
  run: () => Promise<Result>;
};

function securities(data: Item): Result {
  return { value: `本地 ${data.total_count.toLocaleString("zh-CN")} 只` };
}

function market(data: Item): Result {
  const indices = data.indices.length;
  const stocks = data.hot_stocks.length;
  const warning = !indices || !stocks || data.status !== "fresh";
  return {
    value: data.cached_at ? "缓存于 " + data.cached_at.replace("T", " ").slice(0, 19) : "暂无行情缓存",
    detail: `${indices} 个指数 · ${stocks} 只热门股` + (warning ? " · 行情缺失或已过期" : ""),
    warning,
  };
}

async function worker(): Promise<Result> {
  const { worker_active } = await api("/system/status");
  return worker_active
    ? { value: "运行正常" }
    : { value: "未运行", detail: "排队任务可能无法执行", warning: true };
}

const actions: Action[] = [
  {
    name: "证券列表", label: "更新证券列表", icon: Database,
    help: "更新股票代码、名称和拼音索引。搜不到新股或更名股票时可以尝试更新。",
    read: async () => securities(await api("/finance/securities/count")),
    run: async () => {
      const result = await api("/finance/market/sync-securities", {});
      const warning = result.status !== "live" || !result.synced_count;
      return {
        ...securities(result), warning,
        detail: warning ? "证券来源暂不可用，本次未更新，已保留本地证券库" :
          `本次已同步 ${result.synced_count.toLocaleString("zh-CN")} 只证券`,
      };
    },
  },
  {
    name: "市场行情", label: "更新行情与快讯", icon: ChartNoAxesCombined,
    help: "重新获取市场指数、热门股行情和快讯。这里的时间和数量仅反映行情缓存。",
    read: async () => market(await api("/market/overview")),
    run: async () => market(await api("/market/refresh", {})),
  },
  {
    name: "后台服务", label: "检查后台服务", icon: Activity,
    help: "检查负责执行排队任务的后台服务。模型连接可以在上方的模型配置中单独测试。",
    read: worker, run: worker,
  },
];

function MaintenanceItem({ action }: { action: Action }) {
  const [result, setResult] = useState<Result>();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let active = true;
    action.read().then(
      data => { if (active) setResult(data); },
      () => { if (active) setResult({ value: "暂时无法读取", warning: true }); },
    );
    return () => { active = false; };
  }, [action]);

  async function run() {
    setBusy(true);
    try {
      setResult(await action.run());
    } catch {
      setResult({ value: "操作未完成", detail: "请检查服务连接后重试", warning: true });
    } finally {
      setBusy(false);
    }
  }

  return <div className="maintenance-item">
    <strong><action.icon aria-hidden="true" />{action.name}
      <MetricHelp name={action.name} description={action.help} />
    </strong>
    <div className="maintenance-value" role="status" data-warning={result?.warning}>
      {result?.value ?? "读取中…"}
      {result?.detail && <small>{result.detail}</small>}
    </div>
    <button disabled={!result || busy} onClick={run}>{busy ? "正在" + action.label + "…" : action.label}</button>
  </div>;
}

export function DataMaintenance() {
  return <div className="data-maintenance">
    <h3>数据维护</h3>
    <div className="maintenance-grid">
      {actions.map(action => <MaintenanceItem key={action.name} action={action} />)}
    </div>
  </div>;
}
