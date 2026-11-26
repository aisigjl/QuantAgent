import React, {useEffect, useState, useRef} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import {Capabilities} from './Capabilities';
import {Agents} from './Agents';
import {Workflows} from './Workflows';
import {Finance} from './Finance';
import {System} from './System';
export type Item = Record<string, any>;
export async function api(path:string, body?:unknown, method?:string) {
 const r=await fetch('/api/v1'+path,{method:method??(body?'POST':'GET'),headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 if(!r.ok){const err=await r.json();throw new Error(typeof err.detail==='string'?err.detail:JSON.stringify(err.detail))}return r.json();
}
const pages=['工作台','Agent 中心','能力中心','流程工作室','金融应用','运行与成果','设置与迁移'];
const statuses:Item={queued:'等待执行',running:'执行中',succeeded:'已完成',failed:'失败',cancelled:'已取消',waiting_approval:'等待确认',paused_budget:'预算暂停',interrupted:'执行中断'};
function Cost({usage}:{usage:Item}){return <div className="usage-summary"><span>模型调用 {usage.model_calls??0} 次</span><span>工具调用 {usage.tool_calls??0} 次</span><span>已记录输入/输出 token：{usage.prompt_tokens??0} / {usage.completion_tokens??0}</span><strong>{usage.cost_status==='no_model_calls'?'未调用模型':usage.cost==null?'费用未知（价格或用量不完整）':`估算 ${usage.cost.toFixed(6)} ${usage.currency??''}`}</strong>{usage.unknown_calls>0&&<span className="error">{usage.unknown_calls} 个请求结果不明，请先核查服务方记录。</span>}</div>}
const embedded = new URLSearchParams(window.location.search).get('embedded') === '1';
if(embedded)document.documentElement.classList.add('classic-embedded');
function App(){
 const detailRef=useRef<HTMLElement>(null);
 const [page,setPage]=useState('工作台'),[runs,setRuns]=useState<Item[]>([]),[artifacts,setArtifacts]=useState<Item[]>([]),[selected,setSelected]=useState<Item|null>(null),[trace,setTrace]=useState<Item|null>(null),[text,setText]=useState('整理今天需要关注的投资问题'),[error,setError]=useState(''),[targets,setTargets]=useState<Item[]>([]),[target,setTarget]=useState('tool:builtin.echo'),[busy,setBusy]=useState(false),[networkError,setNetworkError]=useState('');
 async function refresh(){try{const [r,a]=await Promise.all([api('/runs'),api('/artifacts')]);setRuns(r);setArtifacts(a);setNetworkError('')}catch(e){setNetworkError(String(e))}}
 useEffect(()=>{void refresh();const id=setInterval(refresh,2500);return()=>clearInterval(id)},[]);
 useEffect(()=>{if(page==='工作台')Promise.all([api('/agents'),api('/workflow-versions')]).then(([a,w])=>setTargets([...a.map((x:Item)=>({value:'agent:'+x.id,label:'Agent · '+x.name})),...w.map((x:Item)=>({value:'workflow:'+x.id,label:'流程 · '+x.name+' / 草案 '+x.draft_version}))])).catch(e=>setError(String(e)))},[page]);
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
 async function inspect(r:Item, reveal=false){const [current,t]=await Promise.all([api('/runs/'+r.id),api('/runs/'+r.id+'/trace')]);setSelected(current);setTrace(t);if(reveal)requestAnimationFrame(()=>detailRef.current?.scrollIntoView({behavior:'smooth',block:'start'}))}
 async function act(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 async function launch(){await act(async()=>{const [kind,id]=target.split(':');const input=kind==='workflow'&&text.trim().startsWith('{')?JSON.parse(text):{text,question:text};const path=kind==='agent'?'/agents/'+id+'/runs':kind==='workflow'?'/workflow-versions/'+id+'/runs':'/runs';const r=await api(path,{title:text.slice(0,60),input,tool_id:id,request_key:crypto.randomUUID()});await inspect(r);await refresh()})}
 return <div className="shell"><aside><div className="brand">Trade<span>AI</span><small>个人金融研究平台</small></div><nav>{pages.map((p,i)=><button key={p} className={p===page?'active':''} onClick={()=>setPage(p)}><span>0{i+1}</span>{p}</button>)}</nav><div className="aside-foot"><i/> 本机工作空间<br/><small>研究 · 验证 · 决策</small></div></aside><main><header><span>WORKSPACE / {page}</span><span className="badge">LOCAL</span></header>{(error||networkError)&&<div role="alert" className="error">{error||networkError}</div>}<section className="heading"><div><p className="eyebrow">YOUR RESEARCH, CONNECTED</p><h1>{page==='工作台'?'从一个问题，开始研究。':page}</h1><p>让分析有据可查，让每一次决策可以复盘。</p></div><div className="date">{new Date().toLocaleDateString('zh-CN')}</div></section>
 {page==='工作台'&&<><div className="composer"><label htmlFor="task">今天想研究什么？</label><textarea id="task" value={text} onChange={e=>setText(e.target.value)}/><div className="composer-bottom"><label>执行方式<select value={target} onChange={e=>setTarget(e.target.value)}><option value="tool:builtin.echo">输入整理 · 内置工具</option>{targets.map(t=><option key={t.value} value={t.value}>{t.label}</option>)}</select></label><button disabled={busy||!text.trim()} onClick={launch}>发起任务 ↗</button></div></div><div className="stats"><article><small>全部任务</small><strong>{runs.length}</strong></article><article><small>正在执行 / 等待确认</small><strong>{runs.filter(r=>['queued','running','waiting_approval'].includes(r.status)).length}</strong></article><article><small>研究成果</small><strong>{artifacts.length}</strong></article></div></>}
 {['工作台','运行与成果'].includes(page)&&<><div className="section-title"><h2>最近任务</h2><span>刷新页面会保留进度</span></div><div className="rows">{runs.length===0?<p className="empty">发起第一个任务，建立你的研究记录。</p>:runs.map(r=><button className="run-row" key={r.id} onClick={()=>act(()=>inspect(r,true))}><div><b>{r.title}</b><small>{new Date(r.created_at).toLocaleString('zh-CN')}</small></div><span className={'status '+r.status}>{statuses[r.status]??r.status}</span><span>↗</span></button>)}</div>
 {selected&&<section ref={detailRef} className="panel"><div className="section-title"><h2>{selected.title}</h2><button onClick={()=>act(()=>inspect(selected))}>更新详情</button>{['queued','running','waiting_approval','paused_budget'].includes(selected.status)&&<button disabled={busy} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/cancel',{});await inspect(selected);await refresh()})}>取消任务</button>}</div><p>状态：{statuses[selected.status]??selected.status}</p><Cost usage={selected.usage}/>{selected.error&&<p className="error">{selected.error}</p>}
 {selected.status==='waiting_approval'&&Object.entries(selected.nodes??{}).filter(([,n])=>(n as Item).status==='waiting_approval').map(([id,n])=><div className="approval-card" key={id}><h3>{(n as Item).prompt??'请确认是否继续'}</h3><pre>{JSON.stringify((n as Item).input,null,2)}</pre>{[true,false].map(approved=><button disabled={busy} key={String(approved)} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/approvals/'+id,{approved});await inspect(selected);await refresh()})}>{approved?'确认并继续':'拒绝并停止'}</button>)}</div>)}
 <div className="toolbar">{selected.status==='interrupted'&&<button disabled={busy} onClick={()=>act(async()=>{await api('/runs/'+selected.id+'/resume',{});await inspect(selected);await refresh()})}>恢复中断任务</button>}{['succeeded','failed','cancelled','interrupted','paused_budget'].includes(selected.status)&&<button disabled={busy} onClick={()=>act(async()=>{const unknown=selected.usage.unknown_calls>0;if(unknown&&!window.confirm('旧请求结果不明，重跑可能重复操作或计费。已核查服务方记录并确定重新运行吗？'))return;const r=await api('/runs/'+selected.id+'/rerun',{title:selected.title,request_key:crypto.randomUUID(),acknowledge_unknown:unknown});await inspect(r);await refresh()})}>按原版本重跑</button>}</div>
 <details><summary>节点、调用记录与输出</summary><pre>{JSON.stringify({nodes:selected.nodes,outputs:selected.outputs,trace},null,2)}</pre></details></section>}
 <div className="section-title"><h2>成果档案</h2></div><div className="cards">{artifacts.map(a=><article className="panel" key={a.id}><small>研究成果</small><h3>{a.title}</h3>{a.data?.download_url&&<a href={a.data.download_url} target="_blank" rel="noreferrer">查看完整结果</a>}{a.data?.answer?<p className="prose">{a.data.answer}</p>:<pre>{JSON.stringify(a.data,null,2)}</pre>}</article>)}</div></>}
 {page==='能力中心'&&<Capabilities/>}{page==='Agent 中心'&&<Agents/>}{page==='流程工作室'&&<Workflows/>}{page==='金融应用'&&<Finance/>}{page==='设置与迁移'&&<System/>}
 </main></div>
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
