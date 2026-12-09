import {useEffect, useState} from 'react';
import {api, openRun, Item} from './api';
import {researcherPresets} from './researcherPresets';

const blank = {name:'新研究员', instructions:'根据工具结果回答，说明证据和缺失项。', connection_id:'', tool_ids:[] as string[], skill_ids:[] as string[], max_model_calls:6, max_tool_calls:10, timeout_seconds:180};

export function Agents(){
 const [agents,setAgents]=useState<Item[]>([]),[connections,setConnections]=useState<Item[]>([]),[tools,setTools]=useState<Item[]>([]),[skills,setSkills]=useState<Item[]>([]);
 const [draft,setDraft]=useState<Item>({...blank}),[question,setQuestion]=useState('请按所选流程分析，并说明证据来源。'),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 async function refresh(){const [a,c,t,s]=await Promise.all([api('/agents'),api('/connections'),api('/tools'),api('/skills')]);setAgents(a);setConnections(c.filter((x:Item)=>x.kind==='model'));setTools(t);setSkills(s)}
 useEffect(()=>{refresh().catch(e=>setMessage(String(e)))},[]);
 async function act(fn:()=>Promise<void>){setBusy(true);setMessage('');try{await fn()}catch(e){setMessage(String(e))}finally{setBusy(false)}}
 function toggle(field:string,id:string){setDraft({...draft,[field]:draft[field].includes(id)?draft[field].filter((x:string)=>x!==id):[...draft[field],id]})}
 function usePreset(preset:Item){setDraft({...blank,name:preset.name,instructions:preset.instructions,connection_id:'default'});setMessage(connections.length?'已载入模板并选择默认模型连接。核对工具权限后保存。':'已载入模板，请先在设置中配置模型连接再保存。')}
 return <><div className="toolbar"><button onClick={()=>{setDraft({...blank});setMessage('')}}>新建 Agent</button><span>运行会固定当前角色、Skill、工具及连接版本。</span></div>
 {message&&<p role="status">{message}</p>}
 {agents.length===0&&<section className="researcher-presets"><div className="section-title"><div><p className="eyebrow">DEFAULT RESEARCHERS</p><h2>从默认研究员开始</h2></div><span>模板不会自动获得工具权限</span></div><p>选择一个职责模板，设置名称并确认工具后保存。研究员运行时会固定当前版本。</p><div className="preset-grid">{researcherPresets.map(p=><article key={p.name}><h3>{p.name}</h3><p>{p.instructions}</p><button disabled={!connections.length} onClick={()=>usePreset(p)}>{connections.length?'载入模板':'先配置模型连接'}</button></article>)}</div></section>}
 <div className="form-grid"><section className="panel"><h2>{draft.id?'编辑研究员':'创建研究员'}</h2>
 <label>名称<input value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
 <label>模型连接<select value={draft.connection_id} onChange={e=>setDraft({...draft,connection_id:e.target.value})}><option value="">请选择模型连接</option><option value="default">使用当前生效默认模型</option>{connections.map(c=><option key={c.id} value={c.id}>{c.name} · {c.model}</option>)}</select></label>
 <label>角色与分析要求<textarea value={draft.instructions} onChange={e=>setDraft({...draft,instructions:e.target.value})}/></label>
 <fieldset><legend>允许使用的工具</legend>{tools.map(t=><label className="check-option" key={t.id}><input type="checkbox" disabled={!t.enabled} checked={draft.tool_ids.includes(t.id)} onChange={()=>toggle('tool_ids',t.id)}/>{t.name}{!t.enabled?'（未启用）':''}</label>)}</fieldset>
 <fieldset><legend>参考 Skill</legend>{skills.length===0?<p>可先在能力中心导入并启用 Skill。</p>:skills.map(s=><label className="check-option" key={s.id}><input type="checkbox" disabled={s.status!=='enabled'} checked={draft.skill_ids.includes(s.id)} onChange={()=>toggle('skill_ids',s.id)}/>{s.name}{s.status!=='enabled'?'（未启用）':''}</label>)}<p>Skill 所需工具必须在上方单独勾选授权。</p></fieldset>
 <div className="form-grid">{[['max_model_calls','模型调用上限',1,30],['max_tool_calls','工具调用上限',0,100],['timeout_seconds','任务时限（秒）',1,1800]].map(([key,label,min,max])=><label key={key}>{label}<input type="number" min={min} max={max} value={draft[key]} onChange={e=>setDraft({...draft,[key]:Number(e.target.value)})}/></label>)}</div>
 <button disabled={busy||!draft.connection_id||!draft.name.trim()} onClick={()=>act(async()=>{const saved=await api('/agents',draft);setDraft(saved);await refresh();setMessage('已保存版本 '+saved.version)})}>保存角色版本</button>
 </section><section className="panel"><h2>已保存的研究员</h2>{agents.length===0?<p>选择模型和工具后保存，即可发起研究。</p>:agents.map(a=><button className="run-row" key={a.id} onClick={()=>setDraft(a)}><div><b>{a.name}</b><small>版本 {a.version} · {a.tool_ids.length} 个工具</small></div><span>编辑 ↗</span></button>)}
 <h2>试运行</h2><p>使用当前选中研究员的最新已保存版本。未保存的编辑不参与本次运行。</p><label>研究问题<textarea value={question} onChange={e=>setQuestion(e.target.value)}/></label>
 <button disabled={busy||!draft.id||!question.trim()} onClick={()=>act(async()=>{const run=await api('/agents/'+draft.id+'/runs',{title:question.slice(0,60),input:{question},request_key:crypto.randomUUID()});openRun(run)})}>发起 Agent 任务 ↗</button>
 <p>模型调用可能产生费用；未配置价格时，费用显示为未知。达到预算后任务会暂停。</p>
 </section></div></>;
}
