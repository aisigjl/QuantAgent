import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
import {Capabilities} from './Capabilities';
import {Agents} from './Agents';
import {Workflows} from './Workflows';
import {Finance} from './Finance';
export type Item = Record<string, any>;
export async function api(path:string, body?:unknown, method?:string) {
 const r=await fetch('/api/v1'+path,{method:method??(body?'POST':'GET'),headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 if(!r.ok){const err=await r.json();throw new Error(typeof err.detail==='string'?err.detail:JSON.stringify(err.detail))}return r.json();
}
const pages=['工作台','Agent 中心','能力中心','流程工作室','金融应用','运行与成果'];
function App(){
 const [page,setPage]=useState('工作台'),[runs,setRuns]=useState<Item[]>([]),[artifacts,setArtifacts]=useState<Item[]>([]),[selected,setSelected]=useState<Item|null>(null),[trace,setTrace]=useState<Item|null>(null),[text,setText]=useState('整理今天需要关注的投资问题'),[error,setError]=useState('');
 async function refresh(){try{const [r,a]=await Promise.all([api('/runs'),api('/artifacts')]);setRuns(r);setArtifacts(a)}catch(e){setError(String(e))}}
 useEffect(()=>{void refresh();const id=setInterval(refresh,2500);return()=>clearInterval(id)},[]);
 async function launch(){try{setError('');const r=await api('/runs',{title:text.slice(0,60),input:{text},request_key:crypto.randomUUID()});setSelected(r);await refresh()}catch(e){setError(String(e))}}
 async function inspect(r:Item){setSelected(await api('/runs/'+r.id));setTrace(await api('/runs/'+r.id+'/trace'))}
 return <div className="shell"><aside><div className="brand">Trade<span>AI</span><small>个人金融研究平台</small></div><nav>{pages.map((p,i)=><button key={p} className={p===page?'active':''} onClick={()=>setPage(p)}><span>0{i+1}</span>{p}</button>)}</nav><div className="aside-foot"><i/> 本机工作空间<br/><small>研究 · 验证 · 决策</small></div></aside><main><header><span>WORKSPACE / {page}</span><span className="badge">LOCAL</span></header>{error&&<div role="alert" className="error">{error}</div>}<section className="heading"><div><p className="eyebrow">YOUR RESEARCH, CONNECTED</p><h1>{page==='工作台'?'从一个问题，开始研究。':page}</h1><p>让分析有据可查，让每一次决策可以复盘。</p></div><div className="date">{new Date().toLocaleDateString('zh-CN')}</div></section>
 {page==='工作台'&&<><div className="composer"><label htmlFor="task">今天想研究什么？</label><textarea id="task" value={text} onChange={e=>setText(e.target.value)}/><div className="composer-bottom"><span>输入整理 · 内置工具</span><button disabled={!text.trim()} onClick={launch}>发起任务 ↗</button></div></div><div className="stats"><article><small>全部任务</small><strong>{runs.length}</strong></article><article><small>正在执行</small><strong>{runs.filter(r=>['queued','running'].includes(r.status)).length}</strong></article><article><small>研究成果</small><strong>{artifacts.length}</strong></article></div></>}
 {['工作台','运行与成果'].includes(page)&&<><div className="section-title"><h2>最近任务</h2><span>刷新页面会保留进度</span></div><div className="rows">{runs.length===0?<p className="empty">发起第一个任务，建立你的研究记录。</p>:runs.map(r=><button className="run-row" key={r.id} onClick={()=>inspect(r)}><div><b>{r.title}</b><small>{new Date(r.created_at).toLocaleString('zh-CN')}</small></div><span className={'status '+r.status}>{({queued:'等待执行',running:'执行中',succeeded:'已完成',failed:'失败',cancelled:'已取消',waiting_approval:'等待确认',paused_budget:'预算暂停',interrupted:'执行中断'} as Item)[r.status]??r.status}</span><span>↗</span></button>)}</div>{selected&&<section className="panel"><div className="section-title"><h2>{selected.title}</h2><button onClick={()=>inspect(selected)}>更新详情</button><button onClick={async()=>{await api('/runs/'+selected.id+'/cancel',{});await inspect(selected);await refresh()}}>取消任务</button></div>{selected.status==='waiting_approval'&&Object.entries(selected.nodes??{}).filter(([,n])=>(n as Item).status==='waiting_approval').map(([id,n])=><div className="approval-card" key={id}><h3>{(n as Item).prompt??'请确认是否继续'}</h3><pre>{JSON.stringify((n as Item).input,null,2)}</pre>{[true,false].map(approved=><button key={String(approved)} onClick={async()=>{try{await api('/runs/'+selected.id+'/approvals/'+id,{approved});await inspect(selected);await refresh()}catch(e){setError(String(e))}}}>{approved?'确认并继续':'拒绝并停止'}</button>)}</div>)}{['succeeded','failed','cancelled','interrupted','paused_budget'].includes(selected.status)&&<button onClick={async()=>{try{const r=await api('/runs/'+selected.id+'/rerun',{title:selected.title,request_key:crypto.randomUUID()});await inspect(r);await refresh()}catch(e){setError(String(e))}}}>按原版本重跑</button>}<pre>{JSON.stringify({status:selected.status,nodes:selected.nodes,usage:selected.usage,error:selected.error,outputs:selected.outputs,trace},null,2)}</pre></section>}<div className="section-title"><h2>成果档案</h2></div><div className="cards">{artifacts.map(a=><article className="panel" key={a.id}><small>研究成果</small><h3>{a.title}</h3><pre>{JSON.stringify(a.data,null,2)}</pre></article>)}</div></>}
 {page==='能力中心'&&<Capabilities/>}
 {page==='Agent 中心'&&<Agents/>}
 {page==='流程工作室'&&<Workflows/>}
 {page==='金融应用'&&<Finance/>}
 {!['工作台','运行与成果','能力中心','Agent 中心','流程工作室','金融应用'].includes(page)&&<section className="panel"><h2>即将接入</h2><p>按平台交付阶段开放配置与运行能力。</p></section>}
 </main></div>
}
createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
