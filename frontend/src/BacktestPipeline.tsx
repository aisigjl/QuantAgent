import type { Item } from './api';

export default function BacktestPipeline({ stages, busy, current }: { stages?: Item[]; busy: boolean; current: string }) {
  const planned = ['确定策略与范围', '同步行情与核验分红', '计算信号、配权与撮合', '评估收益并冻结实验'];
  return <section className="panel backtest-pipeline" aria-label="回测 Pipeline">
    <h2>回测 Pipeline · 从数据到投资决策</h2>
    {current && <strong>当前策略：{current}</strong>}
    <p role="status">{busy ? `正在运行「${current}」，等待服务端返回实际执行记录；首次运行可能需要下载历史数据。` : stages ? '以下为本次运行的实际执行记录，点击步骤查看依据。' : '选好策略后运行回测，即可查看各步骤的实际数据和结果。'}</p>
    <ol className="backtest-steps">{(stages || planned.map((title, i) => ({id: String(i), title, status: 'pending', details: []}))).map((stage, i) => <li key={stage.id} data-status={stage.status}>
      <details open={stage.status === 'failed'}>
        <summary><span>{i + 1}. {stage.title}</span><strong>{stage.status === 'complete' ? '已完成' : stage.status === 'failed' ? '受阻' : '待执行'}</strong></summary>
        {stage.details?.map((line: string, index: number) => <p key={index}>{line}</p>)}
        {!stage.details?.length && <p>{stage.status === 'complete' ? '该步骤已通过。' : '尚无执行记录。'}</p>}
      </details>
    </li>)}</ol>
  </section>;
}
