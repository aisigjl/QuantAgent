import {useEffect, useState} from 'react';
import {api, openRun, type Item} from './api';

export function pageLink(page:string, fields:Record<string,string|number|null|undefined>={}){
 const current=new URLSearchParams(location.search);
 const next=new URLSearchParams({page});
 for(const key of ['embedded','event_id','event_version','account_id','account_version','ticker','as_of','start','end','source_run_id']){
  const value=current.get(key);
  if(value)next.set(key,value);
 }
 for(const [key,value] of Object.entries(fields)){
  if(value==null)next.delete(key);
  else next.set(key,String(value));
 }
 return '/studio/?'+next;
}

export function returnLink(){
 const params=new URLSearchParams(location.search);
 const stored=params.get('from');
 if(stored?.startsWith('/studio/?'))return stored;
 return params.get('event_id')?pageLink('总览'):undefined;
}

const stamp=(value?:string)=>!value?'时间未知':value.length===10?value:new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false});

export function Overview({runs}:{runs:Item[]}){
 const [data,setData]=useState<Item>({events:[],indices:[],securities:[],errors:[]});
 const params=new URLSearchParams(location.search);
 const [event,setEvent]=useState<Item|null>(null);
 const [category,setCategory]=useState('event');
 const [models,setModels]=useState<Item[]>([]);
 const [model,setModel]=useState('');
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const refresh=()=>api('/product/overview').then(setData);
 async function select(item:Item){
  const selected=await api('/product/events/'+item.id+'?version='+item.version);
  setEvent(selected);
  const next=new URL(location.href);
  next.searchParams.set('event_id',item.id);
  next.searchParams.set('event_version',String(item.version));
  history.replaceState(null,'',next);
 }
 useEffect(()=>{refresh().catch(e=>setError(e.message));api('/connections').then(x=>setModels(x.filter((c:Item)=>c.kind==='model'))).catch(e=>setError(e.message));
  const id=params.get('event_id');const version=params.get('event_version');
  if(id&&version)select({id,version}).catch(e=>setError(e.message));
 },[]);
 async function action(fn:()=>Promise<unknown>){setBusy(true);setError('');try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 const evidenceDate=event?.published_at?.slice(0,10);
 return <>
  <section className="panel workspace-hero"><div><h2>市场状态</h2><p>行情缓存时间 {stamp(data.market_updated_at)}{data.market_stale?' · 缓存已过期':''} · 同步事件时间 {stamp(data.refreshed_at)}</p></div>
   <button disabled={busy} onClick={()=>action(async()=>{await api('/product/refresh',{});await refresh()})}>{busy?'处理中…':'刷新行情与公开资料'}</button>
   <div className="market-strip">{data.indices.map((row:Item)=><article key={row.name}><span>{row.name}</span><strong>{row.price??'—'}</strong><small>{row.change_pct??'—'}%</small></article>)}</div>
   {data.securities.length>0&&<div className="toolbar hot-securities">{data.securities.slice(0,8).map((row:Item)=><a key={row.code} href={pageLink('行情与研究',{section:'证券详情',ticker:row.code,event_id:null,event_version:null,from:location.pathname+location.search})}>{row.name} {row.code}</a>)}</div>}
   {data.errors.length>0&&<p className="case-warning">{data.errors.join(' · ')}</p>}
  </section>
  {error&&<p role="alert" className="error">{error}</p>}
  <div className="product-columns">
   <section className="panel"><h2>事件与资料</h2><div className="toolbar">{[['event','事件'],['summary','汇总资料']].map(([id,label])=><button key={id} aria-pressed={category===id} onClick={()=>setCategory(id)}>{label}</button>)}</div>
    {data.events.filter((x:Item)=>x.category===category).length===0&&<p>暂无资料。可刷新公开来源。</p>}
    {data.events.filter((x:Item)=>x.category===category).sort((a:Item,b:Item)=>(b.published_at||'').localeCompare(a.published_at||'')).map((item:Item)=><button className="run-row event-row" aria-pressed={event?.id===item.id} key={item.id} disabled={busy} onClick={()=>action(()=>select(item))}><div><b>{item.title}</b><small>发布 {stamp(item.published_at)}</small></div></button>)}
   </section>
   <section className="panel"><h2>事件预览</h2>{!event?<p>从左侧选择一条资料核对原文。</p>:<>
    <h3>{event.title}</h3>{event.demo&&<p className="case-warning">隔离演练样例</p>}<p>事件版本 {event.version} · 发布 {stamp(event.published_at)}</p>
    {event.materials.map((source:Item)=><details key={source.id} open={event.materials.length===1}><summary>{source.source} · 发布 {stamp(source.published_at)} · 抓取 {stamp(source.fetched_at)}</summary><p className="source-text">{source.text}</p><a href={source.url} target="_blank" rel="noreferrer">打开原文</a></details>)}
    {event.relations.length>0&&<><h4>关联事件</h4><ul>{event.relations.map((r:Item)=><li key={r.id}><a href={pageLink('总览',{event_id:r.related_event.id,event_version:r.related_event.version})}>{r.related_event.title}</a> · {({reprint:'转载',same_fact:'同一事实',followup:'后续进展',contradiction:'信息冲突',followup_candidate:'待核对的更新',same_fact_candidate:'待核对的同文'} as Item)[r.kind]??r.kind} · {r.status==='user_confirmed'?'人工已核对':'待核对'}{r.outdated?' · 引用旧版本':''}</li>)}</ul></>}
    <label>研究方式<select value={model} onChange={e=>setModel(e.target.value)}><option value="">规则核对 · 直接引用原文</option>{!event.demo&&models.map(c=><option key={c.id} value={c.id}>{c.name} · {c.model}</option>)}</select></label>
    <p>{model?'最多 3 次模型调用。费用与用量以运行记录为准。':'生成原文摘录和来源清单。'}</p>
    <div className="toolbar"><button disabled={busy} onClick={()=>action(async()=>openRun(await api('/product/events/'+event.id+'/runs',{event_version:event.version,connection_id:event.demo?null:model||null,ticker:event.tickers?.length===1?event.tickers[0]:null})))}>开始研究</button>
    <a href={pageLink('行情与研究',{section:'证券详情',ticker:event.tickers?.length===1?event.tickers[0]:null,as_of:evidenceDate,from:location.pathname+location.search})}>核对证券行情</a>
    {!event.demo&&<a href={pageLink('行情与研究',{section:'持仓关联',from:location.pathname+location.search})}>核对持仓关联</a>}</div>
   </>}</section>
  </div>
  <section className="panel"><h2>待办</h2>{runs.filter(r=>r.status==='waiting_approval').slice(0,8).map(r=><button key={r.id} className="run-row" onClick={()=>openRun(r)}>{r.title} · 等待确认</button>)}{!runs.some(r=>r.status==='waiting_approval')&&<p>暂无待确认任务。</p>}</section>
 </>;
}

export function SecurityDetail(){
 const params=new URLSearchParams(location.search);
 const endDefault=params.get('as_of')||new Date(Date.now()-86400000).toLocaleDateString('sv-SE',{timeZone:'Asia/Shanghai'});
 const [ticker,setTicker]=useState(params.get('ticker')||'');
 const [start,setStart]=useState(params.get('start')||new Date(Date.parse(endDefault)-120*86400000).toISOString().slice(0,10));
 const [end,setEnd]=useState(params.get('end')||endDefault);
 const [quote,setQuote]=useState<Item|null>(null),[report,setReport]=useState<Item|null>(null);
 const [accounts,setAccounts]=useState<Item[]>([]),[versions,setVersions]=useState<Item[]>([]);
 const [accountId,setAccountId]=useState(params.get('account_id')||''),[version,setVersion]=useState(params.get('account_version')||'');
 const [risk,setRisk]=useState<Item|null>(null),[quantity,setQuantity]=useState(100),[stop,setStop]=useState(''),[side,setSide]=useState('sell');
 const [busy,setBusy]=useState(false),[error,setError]=useState('');
 async function act(fn:()=>Promise<unknown>){setBusy(true);setError('');try{await fn()}catch(e){setError(String(e))}finally{setBusy(false)}}
 async function lookup(code:string){
  setQuote(await api('/product/securities/'+encodeURIComponent(code)));
  setReport((await api('/finance/records/technical_reports')).find((r:Item)=>r.ticker===code&&!r.demo&&r.market_date>=start&&r.market_date<=end)||null);
 }
 useEffect(()=>{api('/finance/accounts').then(setAccounts).catch(e=>setError(e.message));if(/^\d{6}$/.test(ticker))void act(()=>lookup(ticker));},[]);
 useEffect(()=>{setRisk(null);setVersions([]);if(accountId)api('/product/accounts/'+accountId+'/versions').then(setVersions).catch(e=>setError(e.message));},[accountId]);
 useEffect(()=>{const next=new URL(location.href);Object.entries({section:'证券详情',ticker,start,end,account_id:accountId,account_version:version}).forEach(([k,v])=>v?next.searchParams.set(k,v):next.searchParams.delete(k));history.replaceState(null,'',next);},[ticker,start,end,accountId,version]);
 const position=versions.find(x=>String(x.version)===version)?.account.positions.find((p:Item)=>p.ticker===ticker);
 return <section className="panel"><h2>证券详情</h2>{params.get('event_id')&&<p>来自已选事件 · 行情日期可调整</p>}
  <div className="form-grid"><label>六位证券代码<input inputMode="numeric" maxLength={6} value={ticker} onChange={e=>{setTicker(e.target.value);setQuote(null);setReport(null);setRisk(null)}}/></label><label>开始日期<input type="date" value={start} onChange={e=>setStart(e.target.value)}/></label><label>结束日期<input type="date" value={end} onChange={e=>setEnd(e.target.value)}/></label></div>
  <div className="toolbar"><button disabled={busy||!/^\d{6}$/.test(ticker)} onClick={()=>act(()=>lookup(ticker))}>查询最近报价</button><button disabled={busy||!/^\d{6}$/.test(ticker)||!start||!end||start>=end} onClick={()=>act(async()=>openRun(await api('/finance/runs',{kind:'technical',title:ticker+' · 技术研究',tickers:[ticker],start,end,request_key:crypto.randomUUID()})))}>计算历史技术指标</button></div>
  {error&&<p role="alert" className="error">{error}</p>}
  {quote&&<article className="market-strip"><div><b>{quote.name||quote.ticker} · {quote.market}</b><p>{quote.price??'价格未知'} {quote.change_pct!=null?' · '+quote.change_pct+'%':''}</p><small>{quote.source} · {quote.market_date||'日期未知'} · {quote.status==='calendar_unknown'?'交易日历未核对':quote.status==='stale'?'报价已过期':quote.status==='current'?'日期已核对':quote.message}</small></div></article>}
  {report&&<><h3>技术研究</h3><p>历史日线 · 未复权 · 截至 {report.market_date}</p><p>{report.price_action?.summary}</p><div className="market-strip">{Object.entries(report.indicators?.ma||{}).map(([key,v])=><article key={key}><span>{key.split('_').at(-1)} 日均线</span><strong>{typeof v==='number'?v.toFixed(2):'样本不足'}</strong></article>)}</div><a href={pageLink('任务与成果',{run_id:report.run_id})}>查看技术报告</a></>}
  <h3>账户风控</h3><div className="form-grid"><label>研究账户<select value={accountId} onChange={e=>{setAccountId(e.target.value);setVersion('')}}><option value="">请选择账户</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.account.name}</option>)}</select></label><label>账户版本<select disabled={!accountId} value={version} onChange={e=>{setVersion(e.target.value);setRisk(null)}}><option value="">请选择版本</option>{versions.map(v=><option key={v.version} value={v.version}>版本 {v.version}</option>)}</select></label></div>
  {version&&versions.length>0&&<><p>{position?('持有 '+position.quantity+'，可卖 '+position.sellable+'，成本 '+position.cost+' 元'):'该版本未持有此证券。'}</p>
   <div className="form-grid"><label>动作<select value={side} onChange={e=>setSide(e.target.value)}><option value="sell">卖出</option><option value="buy">买入</option></select></label><label>计划数量<input type="number" min={1} value={quantity} onChange={e=>setQuantity(Number(e.target.value))}/></label>{side==='buy'&&<label>止损价<input type="number" step="0.01" value={stop} onChange={e=>setStop(e.target.value)}/></label>}</div>
   <button disabled={busy||!/^\d{6}$/.test(ticker)||quantity<1||(side==='buy'&&Number(stop)<=0)} onClick={()=>act(async()=>setRisk(await api('/product/securities/'+ticker+'/risk',{account_id:accountId,account_version:Number(version),proposal:{action:side,quantity,stop_price:side==='buy'?Number(stop):null,reason:'研究试算'}})))}>检查数量和费用</button>
   {risk&&<p role="status">账户 v{risk.account_version} · 核定 {risk.quantity} 股/份 {risk.estimated_fees!=null?' · 费用 '+risk.estimated_fees+' 元':''} · {risk.reasons.join(' · ')}</p>}</>}
 </section>;
}

export function ExpertPack(){
 const [experts,setExperts]=useState<Item[]>([]),[models,setModels]=useState<Item[]>([]),[model,setModel]=useState(''),[choices,setChoices]=useState<string[]>([]),[status,setStatus]=useState(''),[busy,setBusy]=useState(false);
 useEffect(()=>{api('/product/experts').then(setExperts).catch(e=>setStatus(e.message));api('/connections').then(x=>setModels(x.filter((c:Item)=>c.kind==='model'))).catch(e=>setStatus(e.message));},[]);
 return <section className="panel"><h2>研究专家</h2><p>选择职责和具体权限。真实专家使用已验证的模型连接。</p><label>模型<select value={model} onChange={e=>setModel(e.target.value)}><option value="">选择已验证模型</option>{models.map(m=><option key={m.id} value={m.id} disabled={!m.verified_at}>{m.name} · {m.model}{m.verified_at?'':' · 待验证'}</option>)}</select></label>
 <div className="cards">{experts.map(x=><article key={x.id} className="panel"><label className="check-option"><input type="checkbox" checked={choices.includes(x.id)} onChange={e=>setChoices(e.target.checked?[...choices,x.id]:choices.filter(id=>id!==x.id))}/>{x.name}</label><p>{x.tool_ids.join(' · ')}</p><small>模型 {x.max_model_calls} 次 · 工具 {x.max_tool_calls} 次</small></article>)}</div>
 <div className="toolbar"><button disabled={busy||!model||!choices.length} onClick={async()=>{setBusy(true);try{await api('/product/experts/enable',{connection_id:model,expert_ids:choices});setStatus('专家已启用，可在研究员页面查看。')}catch(e){setStatus(String(e))}finally{setBusy(false)}}}>授权并启用</button><a href={pageLink('设置')}>验证模型连接</a><a href={pageLink('Agent 工作室',{section:'案例库'})}>运行离线案例</a></div>{status&&<p role="status">{status}</p>}</section>;
}

export function EventReport({value}:{value:Item}){
 const context=value.context||{};
 const from=location.pathname+location.search;
 return <><h3>摘要</h3><p>{value.summary}</p><h3>事实与引用</h3>
 {value.findings.map((f:Item,i:number)=><p key={i}>{f.text} {f.citations.map((n:number)=><a key={n} href={'#citation-'+n}>[{n}] </a>)}</p>)}
 <ol>{value.citations.map((c:Item)=><li id={'citation-'+c.citation} key={c.citation}><blockquote>{c.quote}</blockquote><a href={c.url} target="_blank" rel="noreferrer">{c.source} · 核对原文</a> · {stamp(c.published_at)}</li>)}</ol>
 <h3>计算结果</h3><p>{value.calculation}</p><h3>限制</h3><ul>{value.limitations.map((s:string)=><li key={s}>{s}</li>)}</ul>
 <div className="toolbar"><a href={pageLink('总览',{event_id:context.event_id,event_version:context.event_version,from})}>回到事件</a><a href={pageLink('行情与研究',{section:'证券详情',event_id:context.event_id,event_version:context.event_version,ticker:context.ticker,as_of:context.as_of,from})}>查看证券行情</a><a href={pageLink('账户与复盘',{section:'研究复盘',source_run_id:new URLSearchParams(location.search).get('run_id'),event_id:context.event_id,event_version:context.event_version,from})}>记录研究复盘</a></div>
 </>;
}

export function ResearchNotes(){
 const params=new URLSearchParams(location.search);
 const source=params.get('source_run_id')||'';
 const [follow,setFollow]=useState<Item>({prices:[],books:[]}),[book,setBook]=useState('');
 const [accounts,setAccounts]=useState<Item[]>([]),[rows,setRows]=useState<Item[]>([]),[account,setAccount]=useState(params.has('account_id') && params.has('account_version') ? params.get('account_id')+':'+params.get('account_version') : ''),[accountVersions,setAccountVersions]=useState<Item[]>([]),[note,setNote]=useState(''),[choice,setChoice]=useState('继续跟踪'),[status,setStatus]=useState('');
 const accountId=account.split(':')[0];
 useEffect(()=>{let active=true;setAccountVersions([]);if(accountId)api('/product/accounts/'+accountId+'/versions').then(values=>{if(active)setAccountVersions(values)}).catch(e=>{if(active)setStatus(e.message)});return()=>{active=false}},[accountId]);
 useEffect(()=>{if(source)api('/product/follow-up/'+source).then(setFollow).catch(e=>setStatus(e.message));api('/finance/accounts').then(setAccounts).catch(e=>setStatus(e.message));api('/product/reviews').then(setRows).catch(e=>setStatus(e.message))},[]);
 return <section className="panel"><h2>研究复盘</h2>{source&&<><p><a href={pageLink('任务与成果',{run_id:source,view:'report'})}>打开原研究报告</a></p><label>关联账户<select value={accountId} onChange={e=>{const row=accounts.find(a=>a.id===e.target.value);setAccount(row ? row.id+':'+row.version : '');setBook('')}}><option value="">请选择</option>{accounts.map(a=><option key={a.id} value={a.id}>{a.account.name} · v{a.version}</option>)}</select></label>{accountVersions.length>0&&<label>账户版本<select value={account.split(':')[1]} onChange={e=>{setAccount(account.split(':')[0]+':'+e.target.value);setBook('')}}>{accountVersions.map(v=><option key={v.version} value={v.version}>v{v.version}</option>)}</select></label>}<h3>后续行情</h3>{follow.prices.length?follow.prices.map((p:Item)=><p key={p.evidence_id}>{p.ticker} · {p.date} · 收盘 {p.close} 元 · {p.source}</p>):<p>暂无关联的后续日线证据。</p>}<label>前向账本<select value={book} onChange={e=>setBook(e.target.value)}><option value="">暂不关联模拟结果</option>{follow.books.filter((b:Item)=>b.account_id+':'+b.account_version===account).map((b:Item)=><option key={b.id} value={b.id+':'+b.version}>{b.name} · v{b.version}</option>)}</select></label><label>观察结论<select value={choice} onChange={e=>setChoice(e.target.value)}>{['继续跟踪','证据不足','假设已失效'].map(x=><option key={x}>{x}</option>)}</select></label><label>偏差与复盘说明<textarea value={note} onChange={e=>setNote(e.target.value)}/></label><button disabled={!note.trim()||!account} onClick={async()=>{try{const [id,version]=account.split(':');const saved=await api('/product/reviews',{run_id:source,account_id:id,account_version:Number(version),choice,note,book_id:book.split(':')[0]||null,book_version:book?Number(book.split(':')[1]):null});setRows([saved,...rows]);setNote('');setStatus('复盘已保存。')}catch(e){setStatus(String(e))}}}>保存复盘</button></>}{status&&<p role="status">{status}</p>}{rows.filter(r=>!source||r.run_id===source).map(r=><article className="panel" key={r.id}><h3>{r.title}</h3><p>{r.account_name} · v{r.account_version} · {r.choice}</p><p>{r.note}</p>{r.settlement&&<><p>{r.settlement.mode==='replay'?'历史回放':'前向观察'} · 截至 {r.settlement.last_date} · 对账{r.settlement.balanced?'一致':'待核对'} · 费用 {r.settlement.fees.toFixed(2)} 元</p>{r.settlement.equity.map((row:Item)=><p key={row.branch}>{row.branch==='agent'?'研究员分支':'用户分支'} · 期末权益 {row.equity} 元</p>)}</>}</article>)}</section>;
}
