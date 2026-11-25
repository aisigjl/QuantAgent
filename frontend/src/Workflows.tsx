import {useCallback, useEffect, useState, type DragEvent} from 'react';
import {ReactFlow, ReactFlowProvider, Background, Controls, MiniMap, addEdge, useNodesState, useEdgesState, useReactFlow, type Connection, type Node, type Edge} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {api, type Item} from './main';

const kinds:Record<string,string>={input:'输入',agent:'Agent',tool:'工具',condition:'条件',join:'并行汇总',approval:'人工确认',output:'成果输出'};
const configs:Record<string,Item>={input:{},agent:{agent_id:'',arguments:{$ref:'input'}},tool:{tool_id:'builtin.echo',arguments:{$ref:'input'}},condition:{left:{$ref:'input.score'},op:'gte',right:5},join:{},approval:{prompt:'请核对上游结果，确认后继续。'},output:{}};
const initialNodes:Node[]=[{id:'input',position:{x:80,y:100},data:{kind:'input',label:'输入',config:{}}},{id:'review',position:{x:340,y:100},data:{kind:'approval',label:'人工确认',config:configs.approval}},{id:'output',position:{x:600,y:100},data:{kind:'output',label:'成果输出',config:{}}}];
const initialEdges:Edge[]=[{id:'input-review',source:'input',target:'review'},{id:'review-output',source:'review',target:'output'}];
export function Workflows(){return <ReactFlowProvider><Studio/></ReactFlowProvider>}

function Studio(){
 const [nodes,setNodes,onNodesChange]=useNodesState(initialNodes),[edges,setEdges,onEdgesChange]=useEdgesState(initialEdges);
 const [draft,setDraft]=useState<Item>({name:'新流程',max_parallel:3,max_calls:50,timeout_seconds:600});
 const [drafts,setDrafts]=useState<Item[]>([]),[versions,setVersions]=useState<Item[]>([]),[agents,setAgents]=useState<Item[]>([]),[tools,setTools]=useState<Item[]>([]);
 const [selected,setSelected]=useState(''),[selectedEdge,setSelectedEdge]=useState(''),[configText,setConfigText]=useState('{}'),[input,setInput]=useState('{"score":7}'),[version,setVersion]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 const {screenToFlowPosition,fitView}=useReactFlow();
 async function refresh(){const [d,v,a,t]=await Promise.all([api('/workflows'),api('/workflow-versions'),api('/agents'),api('/tools')]);setDrafts(d);setVersions(v);setAgents(a);setTools(t.filter((x:Item)=>x.enabled))}
 useEffect(()=>{refresh().catch(e=>setMessage(String(e)))},[]);
 async function act(fn:()=>Promise<void>){setBusy(true);setMessage('');try{await fn()}catch(e){setMessage(String(e))}finally{setBusy(false)}}
 const onConnect=useCallback((c:Connection)=>setEdges(es=>addEdge({...c,id:crypto.randomUUID()},es)),[setEdges]);
 function add(kind:string,position={x:100+nodes.length*35,y:230}){const id=kind+'_'+crypto.randomUUID().slice(0,8);setNodes(ns=>[...ns,{id,position,data:{kind,label:kinds[kind],config:structuredClone(configs[kind])}}])}
 function onDrop(event:DragEvent){event.preventDefault();const kind=event.dataTransfer.getData('application/tradeai-node');if(kinds[kind])add(kind,screenToFlowPosition({x:event.clientX,y:event.clientY}))}
 function select(n:Node){setSelected(n.id);setSelectedEdge('');setConfigText(JSON.stringify(n.data.config,null,2))}
 function changeConfig(key:string,value:unknown){setNodes(ns=>ns.map(n=>n.id===selected?{...n,data:{...n.data,config:{...(n.data.config as Item),[key]:value}}}:n));setConfigText(t=>{try{return JSON.stringify({...JSON.parse(t),[key]:value},null,2)}catch{return t}})}
 function load(d:Item){setDraft(d);setNodes(d.nodes.map((n:Item)=>({id:n.id,type:'default',position:n.position??{x:0,y:0},data:{kind:n.type,label:n.label??kinds[n.type],config:n.config??{}}})));setEdges(d.edges.map((e:Item,i:number)=>({...e,id:e.id??String(i),label:e.branch==='true'?'满足':e.branch==='false'?'不满足':undefined})));setSelected('');setSelectedEdge('');setMessage('已载入草案版本 '+d.version);requestAnimationFrame(()=>fitView())}
 function serialize(){return {...draft,nodes:nodes.map(n=>({id:n.id,type:n.data.kind,label:n.data.label,position:n.position,config:n.data.config})),edges:edges.map(e=>({id:e.id,source:e.source,target:e.target,...(e.data?.branch?{branch:e.data.branch}:((e as Item).branch?{branch:(e as Item).branch}:{}))}))}}
 const current=nodes.find(n=>n.id===selected),kind=current?.data.kind as string,config=(current?.data.config??{}) as Item;
 const activeEdge=edges.find(e=>e.id===selectedEdge);
 const isConditional=nodes.find(n=>n.id===activeEdge?.source)?.data.kind==='condition';
 return <><div className="toolbar"><button onClick={()=>{setDraft({name:'新流程',max_parallel:3,max_calls:50,timeout_seconds:600});setNodes(initialNodes);setEdges(initialEdges);setSelected('');setVersion('')}}>新建流程</button><select aria-label="选择已保存流程" value={draft.id??''} onChange={e=>{const d=drafts.find(x=>x.id===e.target.value);if(d)load(d)}}><option value="">选择已保存流程</option>{drafts.map(d=><option value={d.id} key={d.id}>{d.name} · 草案 {d.version}</option>)}</select>
 <button disabled={busy} onClick={()=>act(async()=>{const d=await api('/workflows',serialize());setDraft(d);await refresh();setMessage('已保存草案版本 '+d.version)})}>保存草案</button>
 <button disabled={busy} onClick={()=>act(async()=>{const d=await api('/workflows',serialize());setDraft(d);const v=await api('/workflows/'+d.id+'/publish',{});setVersion(v.id);await refresh();setMessage('发布成功：角色、工具和连接版本已固定。')})}>校验并发布</button></div>
 {message&&<p role="status" className="studio-message">{message}</p>}
 <label>流程名称<input value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label>
 <div className="node-palette">{Object.entries(kinds).map(([k,label])=><button key={k} draggable onDragStart={e=>{e.dataTransfer.setData('application/tradeai-node',k);e.dataTransfer.effectAllowed='move'}} onClick={()=>add(k)}>＋ {label}</button>)}</div>
 <p>拖入节点，拖动端点连接；点击节点配置，点击条件连线设置满足/不满足。可用 Delete 删除选中元素。</p>
 <div className="studio-grid"><div className="flow-canvas" onDrop={onDrop} onDragOver={e=>{e.preventDefault();e.dataTransfer.dropEffect='move'}}><ReactFlow nodeDragThreshold={0} onNodeDragStop={(_,n)=>setMessage(`已移动节点 ${n.data.label}，请保存草案。`)} nodes={nodes} edges={edges} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect} onNodeClick={(_,n)=>select(n)} onEdgeClick={(_,e)=>{setSelectedEdge(e.id);setSelected('')}} fitView><Background/><Controls/><MiniMap/></ReactFlow></div>
 <section className="panel inspector"><h2>节点与连线</h2>{current?<><p>{kinds[kind]} · {selected}</p><label>显示名称<input value={String(current.data.label)} onChange={e=>setNodes(ns=>ns.map(n=>n.id===selected?{...n,data:{...n.data,label:e.target.value}}:n))}/></label>
 {kind==='agent'&&<label>研究员<select value={config.agent_id} onChange={e=>changeConfig('agent_id',e.target.value)}><option value="">请选择</option>{agents.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label>}
 {kind==='tool'&&<label>授权工具<select value={config.tool_id} onChange={e=>changeConfig('tool_id',e.target.value)}><option value="">请选择</option>{tools.map(t=><option key={t.id} value={t.id}>{t.name}</option>)}</select></label>}
 {kind==='condition'&&<label>比较方式<select value={config.op} onChange={e=>changeConfig('op',e.target.value)}>{Object.entries({eq:'等于',ne:'不等于',gt:'大于',gte:'大于等于',lt:'小于',lte:'小于等于',contains:'包含'}).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>}
 <label>输入与输出配置<textarea aria-label="节点配置" value={configText} onChange={e=>setConfigText(e.target.value)}/></label><button onClick={()=>act(async()=>{const value=JSON.parse(configText);if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('配置需要 JSON 对象');setNodes(ns=>ns.map(n=>n.id===selected?{...n,data:{...n.data,config:value}}:n));setMessage('已应用节点配置，请保存草案。')})}>应用节点配置</button>
 <p>引用任务输入：{'{"$ref":"input"}'}。引用上游结果：{'{"$ref":"nodes.节点ID.data"}'}。汇总自动收集实际选中分支的结果。</p></>:activeEdge?<><p>{activeEdge.source} → {activeEdge.target}</p>{isConditional?<label>条件分支<select value={String(activeEdge.data?.branch??(activeEdge as Item).branch??'')} onChange={e=>setEdges(es=>es.map(x=>x.id===selectedEdge?{...x,branch:e.target.value,data:{branch:e.target.value},label:e.target.value==='true'?'满足':'不满足'}:x))}><option value="">请选择</option><option value="true">满足</option><option value="false">不满足</option></select></label>:<p>上游完成后执行下游。</p>}<button onClick={()=>{setEdges(es=>es.filter(e=>e.id!==selectedEdge));setSelectedEdge('')}}>删除连线</button></>:<p>选择画布中的节点或连线进行配置。</p>}</section></div>
 <section className="panel"><h2>执行限制与发布版本</h2><div className="form-grid">{[['max_parallel','最多并行节点',1,3],['max_calls','流程总调用上限',0,500],['timeout_seconds','执行时限（秒，不含等待确认）',1,7200]].map(([key,label,min,max])=><label key={key}>{label}<input type="number" min={min} max={max} value={draft[key]} onChange={e=>setDraft({...draft,[key]:Number(e.target.value)})}/></label>)}</div>
 <label>发布版本<select value={version} onChange={e=>setVersion(e.target.value)}><option value="">请选择已发布版本</option>{versions.map(v=><option key={v.id} value={v.id}>{v.name} · 草案 {v.draft_version} · {new Date(v.updated_at).toLocaleString('zh-CN')}</option>)}</select></label>
 <label>本次任务输入<textarea value={input} onChange={e=>setInput(e.target.value)}/></label><button disabled={busy||!version} onClick={()=>act(async()=>{const run=await api('/workflow-versions/'+version+'/runs',{input:JSON.parse(input),title:draft.name,request_key:crypto.randomUUID()});setMessage('已发起任务 '+run.title+'，请在“运行与成果”查看进度并处理人工确认。')})}>运行发布版本 ↗</button><p>编辑草案不会改变已发布版本；重跑使用原任务版本，查看运行详情可发起。</p></section></>;
}
