import {confirmAction} from "./DeskTools";
import {useEffect,useRef,useState} from "react";
import {api,type Item} from "./api";
const blank={name:"",cash:100000,max_single_trade_risk:1000,max_single_position_pct:.25,max_total_position_pct:.8};
export function AccountManager({accounts,refresh}:{accounts:Item[],refresh:()=>Promise<void>}){
 const dlg=useRef<HTMLDialogElement>(null),[id,I]=useState(""),[form,F]=useState<Item>(blank),[msg,M]=useState("");
 async function save(remove=false){try{if(remove&&!await confirmAction("删除此自定义研究账户？"))return;await api("/finance/accounts"+(id?"/"+id:""),remove?undefined:form,remove?"DELETE":id?"PUT":"POST");await refresh();I("");F(blank);M(remove?"已删除":"已保存")}catch(e){M((e as Error).message)}}
 return <><button type="button" onClick={()=>dlg.current?.showModal()}>管理账户</button><dialog className="audit" ref={dlg}><div className="section-title"><h2>管理研究账户</h2><button type="button" onClick={()=>dlg.current?.close()}>关闭</button></div><label>自定义账户<select value={id} onChange={e=>{const a=accounts.find(v=>v.id===e.target.value);I(e.target.value);F(a?{name:a.account.name,cash:a.account.cash,max_single_trade_risk:a.max_single_trade_risk,max_single_position_pct:a.max_single_position_pct,max_total_position_pct:a.max_total_position_pct}:blank)}}><option value="">新建账户</option>{accounts.filter(a=>a.account_type==="custom").map(a=><option key={a.id} value={a.id}>{a.account.name}</option>)}</select></label>
 {Object.entries({name:"账户名称",cash:"可用现金",max_single_trade_risk:"单笔风险预算（元）",max_single_position_pct:"单票上限（0–1）",max_total_position_pct:"总仓位上限（0–1）"}).map(([k,l])=><label key={k}>{l}<input type={k==="name"?"text":"number"} step="any" value={form[k]} onChange={e=>F({...form,[k]:k==="name"?e.target.value:Number(e.target.value)})}/></label>)}<button type="button" onClick={()=>save()}>保存账户</button>{id&&<button type="button" onClick={()=>save(true)}>删除账户</button>}<p role="status">{msg}</p></dialog></>
}
export function SecuritySearch({symbol,change,priority}:{symbol:string,change:(s:string)=>void,priority:Item[]}){
 const [q,Q]=useState(symbol),[rows,R]=useState<Item[]>([]);useEffect(()=>Q(symbol),[symbol]);useEffect(()=>{let active=true;const timer=setTimeout(()=>api("/finance/securities/search?q="+encodeURIComponent(q)).then(v=>{if(active)R(v)}).catch(()=>{if(active)R([])}),250);return()=>{active=false;clearTimeout(timer)}},[q]);
 return <label>标的<input list="trial-tickers" value={q} onChange={e=>{const v=e.target.value;Q(v);change(v)}} placeholder="代码、中文简称或拼音"/><datalist id="trial-tickers">{Array.from(new Map([...priority,...rows].map(r=>[r.symbol||r.ticker,r])).values()).map(r=><option key={r.symbol||r.ticker} value={r.symbol||r.ticker}>{r.name}</option>)}</datalist></label>
}
