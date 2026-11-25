import {useEffect,useState} from 'react';
import {api,type Item} from './main';
export function System(){
 const [status,setStatus]=useState<Item|null>(null),[preview,setPreview]=useState<Item|null>(null),[selected,setSelected]=useState<string[]>([]),[credentials,setCredentials]=useState(false),[records,setRecords]=useState<Item[]>([]),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 async function refresh(){const [s,p,r]=await Promise.all([api('/system/status'),api('/migration/preview'),api('/migration/records')]);setStatus(s);setPreview(p);setRecords(r)}
 useEffect(()=>{refresh().catch(e=>setMessage(String(e)))},[]);
 return <><section className="panel"><div className="section-title"><h2>本机服务</h2><button onClick={()=>refresh().catch(e=>setMessage(String(e)))}>检查状态</button></div><p>{status?.worker_active?'工作进程运行中，可以处理排队任务。':'工作进程未运行；任务将保留在队列中。请使用统一启动入口。'}</p><p>任务中断后，先查看调用记录。“恢复中断任务”复用已完成请求；结果不明时不会自动重发。“重跑”会新建一次运行，可能再次产生费用。</p></section>
 <section className="panel"><h2>导入旧版资料</h2><p>{preview?.note}</p>{preview?.files.map((f:Item)=><label className="check-option" key={f.source}><input type="checkbox" checked={selected.includes(f.source)} onChange={()=>setSelected(selected.includes(f.source)?selected.filter(x=>x!==f.source):[...selected,f.source])}/>{f.source} · {(f.bytes/1024).toFixed(1)} KB</label>)}{preview?.files.length===0&&<p>未发现可导入的旧版资料。</p>}
 <label className="check-option"><input type="checkbox" checked={credentials} onChange={e=>setCredentials(e.target.checked)}/>将旧模型凭据迁入系统凭据库（原文件保留，数据库仅保存引用）</label>
 <button disabled={busy||selected.length===0} onClick={async()=>{setBusy(true);try{const r=await api('/migration/import',{sources:selected,include_credentials:credentials});setMessage(r.results.map((x:Item)=>x.source+'：'+({imported:'已导入',already_imported:'已导入过，已跳过',failed:x.error} as Item)[x.status]).join('\n'));await refresh()}catch(e){setMessage(String(e))}finally{setBusy(false)}}}>导入所选资料</button><p role="status" className="prose">{message}</p></section>
 <section className="panel"><h2>旧版历史档案</h2><p>这些记录不等同于当前平台的行情证据或已验证策略。</p>{records.map(r=><details key={r.id}><summary>{r.source} · {new Date(r.imported_at).toLocaleString('zh-CN')}</summary><pre>{typeof r.content==='string'?r.content:JSON.stringify(r.content,null,2)}</pre></details>)}</section></>;
}
