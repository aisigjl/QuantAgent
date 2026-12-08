import {useEffect,useState} from 'react';
import {api,openRun,type Item} from './main';
import {EquityChart} from './EquityChart';

const initial={
  name:'样本外研究',history_id:'',
  configuration:{kind:'ma_cross',fast:5,slow:20,initial_cash:100000,slippage:.001},
  train_start:'',train_end:'',validation_start:'',validation_end:'',test_start:'',test_end:'',
  fast_values:[4,5,6],slow_values:[18,20,22],
  walk_train_sessions:40,walk_test_sessions:20,parent_id:null as string|null,
};

function ResultMetrics({result}:{result:Item}){
  const cells=[
    ['最终测试收益',`${result.test.return_pct.toFixed(2)}%`,result.test.return_pct>=0?'positive':'negative'],
    ['最大回撤',`${result.test.max_drawdown_pct.toFixed(2)}%`,'negative'],
    ['夏普比率',result.test.sharpe==null?'未知':result.test.sharpe.toFixed(2),'neutral'],
    ['成交次数',String(result.test.trades.length),'neutral'],
    ['期末权益',`${result.test.final_equity.toFixed(2)} 元`,'neutral'],
    ['有效候选',`${result.stability.valid_candidates}/${result.stability.all_candidates}`,'neutral'],
  ];
  return <div className="strategy-metrics">{cells.map(([label,value,tone])=><article key={label}><small>{label}</small><strong className={tone}>{value}</strong></article>)}</div>;
}

export function ResearchLab(){
  const [form,setForm]=useState<Item>(initial),[studies,setStudies]=useState<Item[]>([]),[histories,setHistories]=useState<Item[]>([]),[selected,setSelected]=useState<Item|null>(null),[results,setResults]=useState<Item|null>(null),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  async function refresh(){const [a,e]=await Promise.all([api('/finance/research'),api('/finance/evidence')]);setStudies(a);setHistories(e.filter((x:Item)=>x.kind==='history'&&x.quality==='verified'))}
  useEffect(()=>{refresh().catch(e=>setMessage(String(e)))},[]);
  async function act(fn:()=>Promise<void>){setBusy(true);setMessage('');try{await fn()}catch(e){setMessage(String(e))}finally{setBusy(false)}}
  async function choose(id:string){if(!id){setForm({...form,history_id:''});return}const evidence=await api('/finance/evidence/'+id);const bars=evidence.normalized.bars;const n=bars.length;const next={...form,history_id:id};if(n>90)Object.assign(next,{train_start:bars[24].date,train_end:bars[Math.floor(n*.5)].date,validation_start:bars[Math.floor(n*.5)+1].date,validation_end:bars[Math.floor(n*.75)].date,test_start:bars[Math.floor(n*.75)+1].date,test_end:bars[n-1].date});setForm(next)}
  async function inspectStudy(study:Item){setSelected(study);setResults(await api('/finance/research/'+study.id+'/results'))}
  async function freeze(){const study=await api('/finance/research',form);setSelected(study);setResults(null);await refresh();setMessage('窗口、证据和参数邻域已冻结。下一步运行实验，或基于当前实验派生新版本。')}
  const latest=results?.results?.[0];
  return <>
    <section className="panel strategy-workbench">
      <div className="section-title"><div><p className="eyebrow">TRACEABLE STRATEGY LAB</p><h2>可追溯策略实验</h2></div><span>冻结窗口 · 完整尝试 · 未触碰的最终测试</span></div>
      <p>先选择真实历史证据并冻结训练、验证、最终测试窗口，再运行参数邻域和走步验证。查看最终测试结果后，该测试集即视为已暴露，后续调整必须派生新实验。</p>
      <div className="strategy-note"><b>研究口径</b><span>次日开盘成交 · T+1 · 佣金、最低佣金、印花税、过户费、滑点 · 各走步折次独立资金</span></div>
      <div className="form-grid">
        <label>实验名称<input value={form.name} onChange={e=>setForm({...form,name:e.target.value})}/></label>
        <label>历史证据<select value={form.history_id} onChange={e=>act(()=>choose(e.target.value))}><option value="">请选择真实历史证据</option>{histories.map(h=><option key={h.id} value={h.id}>{h.source} · 截至 {h.market_date} · {h.id.slice(0,8)}</option>)}</select></label>
      </div>
      {histories.length===0&&<div className="strategy-empty"><b>还没有可用的历史证据</b><p>请先从“行情与研究 → 研究任务”发起一次历史技术分析任务，完成后回到这里选择该证据。</p><a href="?page=行情与研究&section=研究任务">去准备历史证据</a></div>}
      <div className="form-grid strategy-window-grid">{[['train_start','训练起点'],['train_end','训练终点'],['validation_start','验证起点'],['validation_end','验证终点'],['test_start','最终测试起点'],['test_end','最终测试终点']].map(([key,label])=><label key={key}>{label}<input type="date" value={form[key]} onChange={e=>setForm({...form,[key]:e.target.value})}/></label>)}</div>
      <div className="form-grid">
        <label>策略类型<select value={form.configuration.kind} onChange={e=>setForm({...form,configuration:{...form.configuration,kind:e.target.value}})}><option value="ma_cross">均线交叉</option><option value="breakout">收盘突破</option></select></label>
        <label>初始研究资金（元）<input type="number" min="1" value={form.configuration.initial_cash} onChange={e=>setForm({...form,configuration:{...form.configuration,initial_cash:Number(e.target.value)}})}/></label>
      </div>
      <div className="form-grid">{([["fast_values","短窗口邻域（逗号分隔）"],["slow_values","长窗口邻域（逗号分隔）"]] as [string,string][]).map(([key,label])=><label key={key}>{label}<input value={form[key].join(',')} onChange={e=>setForm({...form,[key]:e.target.value.split(',').map(Number)})}/></label>)}{([['walk_train_sessions','走步训练交易日数'],['walk_test_sessions','走步测试交易日数']] as [string,string][]).map(([key,label])=><label key={key}>{label}<input type="number" value={form[key]} onChange={e=>setForm({...form,[key]:Number(e.target.value)})}/></label>)}</div>
      {form.parent_id&&<p className="case-warning">当前内容派生自实验 {form.parent_id.slice(0,8)}。保存后会创建新实验，原实验和已暴露结果不会被改写。</p>}
      <div className="toolbar"><button disabled={busy||!form.history_id||!form.name.trim()} onClick={()=>act(freeze)}>冻结为新实验</button><span>默认滑点 0.1%，使用平台统一的风险和费用规则。</span></div>
    </section>
    {message&&<p role="status" className="studio-message">{message}</p>}
    <section className="panel strategy-studies"><div className="section-title"><h2>已冻结实验</h2><span>{studies.length} 个版本</span></div>{studies.length===0?<p>尚未创建实验。选择历史证据并冻结窗口后会显示在这里。</p>:<div className="rows">{studies.map(study=><button className="run-row" key={study.id} onClick={()=>act(()=>inspectStudy(study))}><div><b>{study.spec.name}</b><small>测试 {study.spec.test_start} → {study.spec.test_end} · 冻结于 {new Date(study.created_at).toLocaleString('zh-CN')}</small></div><span className="status">{study.status==='frozen'?'已冻结':study.status}</span><span>查看 ↗</span></button>)}</div>}</section>
    {selected&&<section className="panel strategy-detail">
      <div className="section-title"><div><p className="eyebrow">FROZEN PROTOCOL</p><h2>{selected.spec.name}</h2></div><span>证据 {selected.history_snapshot.id.slice(0,8)} · 指纹 {selected.fingerprint.slice(0,10)}</span></div>
      <p>{selected.protocol}</p>
      <div className="toolbar"><button disabled={busy} onClick={()=>act(async()=>{const run=await api('/finance/research/'+selected.id+'/runs',{request_key:'oos:'+selected.id});setMessage('实验已进入任务队列。完成后回到本页刷新结果。');openRun(run)})}>运行冻结实验</button><button disabled={busy} onClick={()=>act(async()=>setResults(await api('/finance/research/'+selected.id+'/results')))}>刷新结果与全部尝试</button><button disabled={busy} onClick={()=>{setForm({...selected.spec,parent_id:selected.id,name:selected.spec.name+' · 派生'});setMessage('已载入派生参数。修改后保存会创建新实验，原实验保持不变。');window.scrollTo({top:0,behavior:'smooth'})}}>派生新实验</button></div>
      {(selected.previously_exposed||results?.exposures.length>0)&&<p className="case-warning">此实验的最终测试集已被评价。后续调参必须使用新的独立测试窗口。</p>}
      {latest?<article className="strategy-result">
        <div className="section-title"><h2>最终测试结果</h2><span>所选参数 {latest.selected.fast} / {latest.selected.slow}</span></div>
        <ResultMetrics result={latest}/>
        {latest.previously_exposed&&<p className="case-warning">该测试窗口与既往已见区间重叠。</p>}<h3>权益曲线</h3><EquityChart rows={latest.test.equity} label="最终测试扣费权益曲线"/>
        <div className="table-scroll strategy-result-table"><table><thead><tr><th>场景</th><th>收益</th><th>最大回撤</th><th>成交次数</th><th>期末持仓</th></tr></thead><tbody><tr><td>基础</td><td>{latest.test.return_pct.toFixed(2)}%</td><td>{latest.test.max_drawdown_pct.toFixed(2)}%</td><td>{latest.test.trades.length}</td><td>{latest.test.open_quantity}</td></tr><tr><td>费用压力</td><td>{latest.stress.return_pct.toFixed(2)}%</td><td>{latest.stress.max_drawdown_pct.toFixed(2)}%</td><td>{latest.stress.trades.length}</td><td>{latest.stress.open_quantity}</td></tr><tr><td>同约束买入持有</td><td>{latest.buy_hold.return_pct.toFixed(2)}%</td><td>{latest.buy_hold.max_drawdown_pct.toFixed(2)}%</td><td>{latest.buy_hold.trades.length}</td><td>{latest.buy_hold.open_quantity}</td></tr><tr><td>现金对照</td><td>0.00%</td><td>0.00%</td><td>0</td><td>0</td></tr></tbody></table></div>
        <p>验证期邻域收益范围 {latest.stability.validation_return_min.toFixed(2)}%—{latest.stability.validation_return_max.toFixed(2)}%，有效候选 {latest.stability.valid_candidates}/{latest.stability.all_candidates}。</p>
        <details open><summary>走步验证</summary><div className="table-scroll"><table><thead><tr><th>测试窗口</th><th>参数</th><th>收益</th><th>最大回撤</th><th>成交次数</th></tr></thead><tbody>{latest.walk_forward.map((fold:Item,index:number)=><tr key={index}><td>{fold.test_start} → {fold.test_end}</td><td>{fold.selected.fast}/{fold.selected.slow}</td><td>{fold.result.metrics.return_pct.toFixed(2)}%</td><td>{fold.result.metrics.max_drawdown_pct.toFixed(2)}%</td><td>{fold.result.metrics.trades}</td></tr>)}</tbody></table></div></details>
        <details><summary>成交、拒单与研究限制</summary><pre>{JSON.stringify({trades:latest.test.trades,rejected:latest.test.rejected,limitations:latest.limitations},null,2)}</pre></details>
        <details><summary>完整研究结果</summary><pre>{JSON.stringify(latest,null,2)}</pre></details>
      </article>:<div className="strategy-empty"><b>实验已冻结，尚未生成结果</b><p>运行冻结实验后，这里会显示指标卡、权益曲线、费用压力、同约束买入持有、走步验证和全部尝试。</p></div>}
      <details><summary>全部参数尝试账本（包括失败）· {results?.trials.length??0} 条</summary><pre>{JSON.stringify(results?.trials??[],null,2)}</pre></details>
    </section>}
  </>;
}
