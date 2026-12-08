import React, {useEffect, useState, useRef} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import {Capabilities} from './Capabilities';
import {Agents} from './Agents';
import {Workflows} from './Workflows';
import {Finance} from './Finance';
import {Evaluations} from './Evaluations';
import {Overview,EventReport,ExpertPack,pageLink,returnLink} from './Product';
import {Cases} from './Cases';
import {Connections} from './Connections';
import {DataQuality} from './DataQuality';
import {System} from './System';
export type Item = Record<string, any>;
export class ApiError extends Error { constructor(message:string, public detail:unknown){super(message)} }
export async function api(path:string, body?:unknown, method?:string) {
 const r=await fetch('/api/v1'+path,{method:method??(body?'POST':'GET'),headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 if(!r.ok){const err=await r.json();throw new ApiError(typeof err.detail==='string'?err.detail:'请检查标记的字段后重试',err.detail)}return r.json();
}
const pages=['总览','行情与研究','策略实验','账户与复盘','Agent 工作室','任务与成果','设置'];
const params=new URLSearchParams(window.location.search);
const locationKey='quant.location.'+(params.get('page')||'总览');
let remembered:Item={};try{remembered=JSON.parse(sessionStorage.getItem(locationKey)||'{}')}catch{/* ignore invalid local state */}
export function openRun(run:Item){window.dispatchEvent(new CustomEvent('quant-run',{detail:run}));}
const statuses:Item={queued:'等待执行',running:'执行中',succeeded:'已完成',failed:'失败',cancelled:'已取消',waiting_approval:'等待确认',paused_budget:'预算暂停',interrupted:'执行中断'};
function Cost({usage}:{usage:Item}){return <div className="usage-summary"><span>模型调用 {usage.model_calls??0} 次</span><span>工具调用 {usage.tool_calls??0} 次</span><span>已记录输入/输出 token：{usage.tokens_known===false?'未知':(usage.prompt_tokens??0)+' / '+(usage.completion_tokens??0)}</span><strong>{usage.cost_status==='no_model_calls'?'未调用模型':usage.cost==null?'费用未知（价格或用量不完整）':`估算 ${usage.cost.toFixed(6)} ${usage.currency??''}`}</strong>{usage.unknown_calls>0&&<span className="error">{usage.unknown_calls} 个请求结果不明，请先核查服务方记录。</span>}</div>}
function ReportSummary({data}:{data:Item}){
 const value=data?.output??data;
 if(value?.report_type==='event_review')return <EventReport value={value}/>;
 if(value?.summary)return <p>{value.summary}</p>;
 if(value?.answer)return <p className="prose">{value.answer}</p>;
 if(value?.alternatives)return <><p>{value.scope}</p>{value.alternatives.map((a:Item,i:number)=><div key={i}><h4>{a.proposal.ticker} · {a.proposal.action==='hold'?'维持现状':a.proposal.action==='buy'?'条件买入':'条件卖出'}</h4><p>{a.quantity} 股/份 · {a.reasons?.join('；')}</p><p>依据：{a.proposal.reason||'未提供文字依据'}</p></div>)}<p>限制：方案互斥，不代表真实成交。</p></>;
 if(value?.materials)return <>{value.materials.map((m:Item)=><div key={m.evidence_id}><h4>{m.title}</h4><p>{m.excerpt}</p><a href={m.url} target="_blank" rel="noreferrer">核对来源</a></div>)}<p>{value.notes?.join('；')}</p>{value.analysis?.answer&&<p className="prose">研究员解读：{value.analysis.answer}</p>}</>;
 if(value?.results)return <p>研究回测：扣费收益 {value.results.base?.return_pct?.toFixed(2)}%，最大回撤 {value.results.base?.max_drawdown_pct?.toFixed(2)}%。尚未经过样本外与前向验证。</p>;
 return <p>{value?.note||value?.scope||'结构化成果已保存；展开核对完整数据。'}</p>;
}
function ReportView({run}:{run:Item}){
 const [report,setReport]=useState<Item|null>(null),[error,setError]=useState('');
 useEffect(()=>{if(run.artifact_id)api('/artifacts/'+run.artifact_id).then(setReport).catch(e=>setError(e.message));},[run.artifact_id]);
 const response=run.artifact_id?'/api/v1/artifacts/'+run.artifact_id:'';
 return <section className="panel"><a href={pageLink('任务与成果',{run_id:run.id,view:'detail'})}>← 返回任务详情</a><h2>{run.title}</h2>{error&&<p role="alert">{error}</p>}{report?<><ReportSummary data={report.data}/><details><summary>原始报告数据</summary><pre>{JSON.stringify(report.data,null,2)}</pre></details><a href={response} download={run.id+'.json'}>下载原始数据</a></>:<p>{run.artifact_id?'正在读取报告…':'此任务暂无可读成果。'}</p>}</section>
}
const embedded = window.self!==window.top || new URLSearchParams(window.location.search).get('embedded') === '1';
if(embedded)document.documentElement.classList.add('classic-embedded');
function App(){
 const studioTabs=['案例库','专家配置','研究员','流程编排','Skill与工具','增量评测'];
 const [studioTab,setStudioTab]=useState(studioTabs.includes(params.get('section')||'')?params.get('section')!:'案例库');
 const detailRef=useRef<HTMLElement>(null);
 const [view,setView]=useState(params.get('view')||'detail'),[search,setSearch]=useState('');
 const back=returnLink();
 const [page,setPage]=useState(params.get('embedded')==='1'?(remembered.page||params.get('page')||'总览'):(params.get('page')||'总览')),[runs,setRuns]=useState<Item[]>([]),[selected,setSelected]=useState<Item|null>(null),[trace,setTrace]=useState<Item|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[networkError,setNetworkError]=useState('');
 useEffect(()=>{const handler=(event:Event)=>{const r=(event as CustomEvent).detail;setView('detail');void inspect(r,true).catch(e=>setError(String(e)));};window.addEventListener('quant-run',handler);const id=params.get('run_id')||params.get('run')||(params.get('embedded')==='1'&&!params.has('view')&&remembered.page==='任务与成果'?remembered.run:null);if(id)void inspect({id},true).catch(e=>setError(String(e)));return()=>window.removeEventListener('quant-run',handler)},[]);
 useEffect(()=>{const url=new URL(window.location.href);url.searchParams.set('page',page);history.replaceState(null,'',url);sessionStorage.setItem(locationKey,JSON.stringify({page,run:selected?.id||null}))},[page,selected?.id]);
 async function refresh(){try{const r=await api('/runs');setRuns(r);setNetworkError('')}catch(e){setNetworkError(String(e))}}
 useEffect(()=>{void refresh();const id=setInterval(refresh,2500);return()=>clearInterval(id)},[]);
 const terminalSelection=selected&&['succeeded','failed','cancelled','interrupted','paused_budget'].includes(selected.status);
 useEffect(()=>{
  if(!selected||terminalSelection)return;
  const id=selected.id, cursorKey='tradeai.events.'+id;let live=true,timer:ReturnType<typeof setTimeout>|undefined;
  const sync=()=>{Promise.all([api('/runs/'+id),api('/runs/'+id+'/trace')]).then(([r,t])=>{if(live){setSelected(r);setTrace(t)}}).catch(e=>{if(live)setNetworkError(String(e))})};
  const events=new EventSource('/api/v1/runs/'+id+'/events?after='+encodeURIComponent(sessionStorage.getItem(cursorKey)??'0'));
  events.onmessage=event=>{if(event.lastEventId)sessionStorage.setItem(cursorKey,event.lastEventId);if(timer)clearTimeout(timer);timer=setTimeout(sync,150)};
  // EventSource reconnects with Last-Event-ID; a slow fallback also covers missed terminal events.
  const fallback=setInterval(sync,10000);
  return()=>{live=false;events.close();clearInterval(fallback);if(timer)clearTimeout(timer)};
 },[selected?.id,terminalSelection]);
 async function inspect(r:Item, reveal=false){const previous=location.pathname+location.search;setPage('任务与成果');const url=new URL(window.location.href);if(!url.searchParams.has('run_id')&&!url.searchParams.has('run')&&url.searchParams.get('page')!=='任务与成果')url.searchParams.set('from',previous);url.searchParams.delete('run');url.searchParams.set('run_id',r.id);url.searchParams.set('page','任务与成果');history.replaceState(null,'',url);const [current,t]=await Promise.all([api('/runs/'+r.id),api('/runs/'+r.id+'/trace')]);setSelected(current);setTrace(t);if(reveal)requestAnimationFrame(()=>detailRef.current?.scrollIntoView({behavior:'smooth',block:'start'}))}
 async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 return <div className="shell"><aside><div className="brand">Trade<span>AI</span><small>个人金融研究平台</small></div><nav>{pages.map(p=><button key={p} className={p===page?'active':''} onClick={()=>{setSelected(null);setPage(p);const url=new URL(location.href);for(const key of ['run_id','run','view','section'])url.searchParams.delete(key);history.replaceState(null,'',url)}} aria-current={p===page?'page':undefined}>{p}</button>)}</nav><div className="aside-foot"><i/> 本机工作空间<br/><small>研究 · 验证 · 决策</small></div></aside><main><header><span>WORKSPACE / {page}</span><span className="badge">LOCAL</span></header>{(error||networkError)&&<div role="alert" className="error">{error||networkError}</div>}<section className="heading"><div><p className="eyebrow">YOUR RESEARCH, CONNECTED</p><h1>{page==='总览'?'从一个问题，开始研究。':page}</h1><p>让分析有据可查，让每一次决策可以复盘。</p></div><div className="date">{new Date().toLocaleDateString('zh-CN')}</div></section>
 {back&&<a className="back-link" href={back}>← 返回来源页面</a>}
 {page==='总览'&&<Overview runs={runs}/>}
 {page==='任务与成果'&&!selected&&<section className="panel"><h2>任务列表</h2><label>搜索名称或状态<input value={search} onChange={e=>setSearch(e.target.value)}/></label><div className="rows">{runs.filter(r=>(r.title+' '+(statuses[r.status]??r.status)).includes(search)).slice(0,search?100:20).map(r=><a key={r.id} className="run-row" href={pageLink('任务与成果',{run_id:r.id,view:'detail'})}><div><b>{r.title}</b><small>{new Date(r.created_at).toLocaleString('zh-CN')}</small></div><span className={'status '+r.status}>{statuses[r.status]??r.status}</span></a>)}</div>{runs.length===0&&<p>还没有研究任务。</p>}</section>}
 {page==='任务与成果'&&selected&&view==='detail'&&<><a href={pageLink('任务与成果',{run_id:null,view:'list'})}>← 任务列表</a>
 {selected&&<section ref={detailRef} className="panel"><div className="section-title"><h2>{selected.title}</h2><button onClick={()=>act(()=>inspect(selected))}>更新详情</button>{['queued','running','waiting_approval','paused_budget'].includes(selected.status)&&<button disabled={busy} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/cancel',{});await inspect(selected);await refresh()})}>取消任务</button>}</div><p>状态：{statuses[selected.status]??selected.status}</p>{selected.demo?<p>离线模拟：未请求付费模型 · 模拟模型 {selected.usage.model_calls??0} 次 · 工具 {selected.usage.tool_calls??0} 次</p>:<Cost usage={selected.usage}/>}{selected.demo&&<p className="case-warning">离线演示 · 模拟模型与固定样例，不代表真实投资分析或付费调用。</p>}{selected.status==='succeeded'&&<p><a href={'?page=行情与研究&section=证据库&related_run='+selected.id}>查看关联证据</a> · <a href={'?page=账户与复盘&section=持仓方案与复盘&related_run='+selected.id}>查看方案与复盘</a> · <a href={'?page=策略实验&section=策略实验&related_run='+selected.id}>查看实验结果</a></p>}{selected.error&&<p className="error">{selected.error}</p>}
 {selected.status==='waiting_approval'&&Object.entries(selected.nodes??{}).filter(([,n])=>(n as Item).status==='waiting_approval').map(([id,n])=><div className="approval-card" key={id}><h3>{(n as Item).prompt??'请确认是否继续'}</h3><pre>{JSON.stringify((n as Item).input,null,2)}</pre>{[true,false].map(approved=><button disabled={busy} key={String(approved)} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/approvals/'+id,{approved});await inspect(selected);await refresh()})}>{approved?'确认并继续':'拒绝并停止'}</button>)}</div>)}
 <div className="toolbar">{selected.status==='interrupted'&&<button disabled={busy} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/resume',{});await inspect(selected);await refresh()})}>恢复中断任务</button>}{['succeeded','failed','cancelled','interrupted','paused_budget'].includes(selected.status)&&<button disabled={busy} onClick={()=>act(async()=>{const unknown=selected.usage.unknown_calls>0;if(unknown&&!window.confirm('旧请求结果不明，重跑可能重复操作或计费。已核查服务方记录并确定重新运行吗？'))return;const r=await api('/runs/'+selected.id+'/rerun',{title:selected.title,request_key:crypto.randomUUID(),acknowledge_unknown:unknown});await inspect(r);await refresh()})}>按原版本重跑</button>}</div>
 <h3>本次执行</h3><div className="product-timeline">{(trace?.calls??[]).map((c:Item)=><p key={c.id}>{c.result.tool_id|| (c.result.kind==='model'?'研究模型':c.node_id)} · {c.status==='completed'?(c.result.success===false?'执行失败':'已完成'):c.status==='pending'?'执行中':'结果待核对'}</p>)}{!trace?.calls?.length&&<p>尚无调用记录。</p>}</div>
 {selected.status==='succeeded'&&<a href={pageLink('任务与成果',{run_id:selected.id,view:'report'})}>查看完整报告 →</a>}
 <details><summary>节点、调用记录与输出</summary><pre>{JSON.stringify({nodes:selected.nodes,outputs:selected.outputs,trace},null,2)}</pre></details></section>}</>}
 {page==='任务与成果'&&selected&&view==='report'&&<ReportView run={selected}/>}
 {['行情与研究','策略实验','账户与复盘'].includes(page)&&<Finance key={page} area={page}/>}
 {page==='Agent 工作室'&&<><div className="toolbar">{studioTabs.map(t=><button key={t} onClick={()=>setStudioTab(t)}>{t}</button>)}</div>{studioTab==='案例库'&&<Cases/>}{studioTab==='专家配置'&&<ExpertPack/>}{studioTab==='增量评测'&&<Evaluations/>}{studioTab==='研究员'&&<Agents/>}{studioTab==='流程编排'&&<Workflows/>}{studioTab==='Skill与工具'&&<Capabilities/>}</>}
 {embedded&&page!==params.get('page')&&<button onClick={()=>{setPage(params.get('page')||'总览');setSelected(null)}}>返回本栏目</button>}
 {page==='设置'&&<><Connections/><DataQuality/><System/></>}

 </main></div>
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
