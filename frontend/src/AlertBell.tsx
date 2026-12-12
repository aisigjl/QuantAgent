import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type Item } from './api';
import './alerts.css';

function stored(key:string): string[] {
  try { return JSON.parse(localStorage.getItem(key) || '[]'); } catch { return []; }
}
const readKey = 'quantagent.alerts.read';
const notifiedKey = 'quantagent.alerts.notified';
const timestamp = (value:string) => value?.length === 10 ? value : value ? new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '时间未知';
function notify(row:Item) {
  if ('Notification' in window && Notification.permission === 'granted') {
    try {
      const notice = new Notification(`${row.demo ? '演示 · ' : ''}${row.name} ${row.symbol}`, {body:row.reason,tag:row.id});
      notice.onclick = () => { window.focus(); window.location.assign(row.href); notice.close(); };
    } catch { /* Mobile platforms may require a service worker; the in-app toast remains available. */ }
  }
}

export function AlertBell() {
  const [open, setOpen] = useState(false), [rows, setRows] = useState<Item[]>([]);
  const [notes, setNotes] = useState<string[]>([]), [read, setRead] = useState<string[]>(()=>stored(readKey));
  const [enabled, setEnabled] = useState(false), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Item>(), [delivery, setDelivery] = useState('');
  const enabledRef = useRef(false);
  useEffect(()=>{ enabledRef.current=enabled; },[enabled]);
  useEffect(()=>{
    let alive=true;
    const ready=api('/alerts/config').then(c=>{if(alive){setEnabled(c.desktop_enabled);enabledRef.current=c.desktop_enabled}}).catch(e=>{if(alive)setError(e.message)});
    async function refresh() {
      try {
        const result=await api('/alerts');
        if(!alive)return;
        setRows(old=>[...old.filter(x=>x.demo),...result.items]); setNotes(result.notes); setError('');
        const notified=new Set(stored(notifiedKey));
        const fresh=result.items.filter((x:Item)=>!notified.has(x.id));
        if(fresh.length) {
          setToast(fresh[0]);
          if(enabledRef.current) notify(fresh[0]);
          fresh.forEach((r:Item)=>notified.add(r.id));
          localStorage.setItem(notifiedKey,JSON.stringify([...notified].slice(-500)));
        }
      } catch(e) {if(alive)setError((e as Error).message)}
    }
    void ready.then(()=>{if(alive)void refresh()});
    const timer=window.setInterval(()=>{if(document.visibilityState==='visible')void refresh()},60000);
    return()=>{alive=false;window.clearInterval(timer)};
  },[]);
  function mark(ids:string[]) {
    const next=[...new Set([...read,...ids])].slice(-500); setRead(next); localStorage.setItem(readKey,JSON.stringify(next));
  }
  async function toggle() {
    setError('');
    if(!enabled) {
      if(!('Notification' in window)){setError('此浏览器不支持桌面通知；仍会显示站内预警。');return;}
      const permission=await Notification.requestPermission();
      if(permission!=='granted'){setError('未获得通知权限；仍会显示站内预警。');return;}
    }
    try {const c=await api('/alerts/config',{desktop_enabled:!enabled},'PUT');setEnabled(c.desktop_enabled)} catch(e){setError((e as Error).message)}
  }
  async function demo() {
    setBusy(true);setError('');setDelivery('');
    try {
      const result=await api('/alerts/test-push',{});
      setRows(old=>[result.alert,...old]);setToast(result.alert);
      if(enabled)notify(result.alert);
      setDelivery(result.delivery.message);
      if(result.delivery.status==='queued') {
        const poll=async()=>{
          const current=await api('/alerts/deliveries/'+result.delivery.id);
          setDelivery(current.message);
          return current.status==='queued';
        };
        for(let i=0;i<6;i++){if(!await poll())break;await new Promise(resolve=>setTimeout(resolve,2000));}
      }
    } catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  const unread=rows.filter(r=>!read.includes(r.id)).length;
  return <div className="alert-bell">
    <button className="alert-trigger" aria-label={`预警，${unread} 条未读`} aria-expanded={open} onClick={()=>setOpen(!open)}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg>
      {unread>0&&<span className="alert-count">{unread>99?'99+':unread}</span>}
    </button>
    {open&&<section className="alert-popover" aria-label="预警中心">
      <div className="toolbar"><h2>预警中心</h2><button onClick={()=>setOpen(false)} aria-label="关闭预警面板">关闭</button></div>
      <p>页面打开时每分钟扫描人民币持仓与自选；使用近期报价与已同步新闻。港美股暂未接入预警，关闭页面后不提供后台监控。</p>
      <div className="toolbar"><label><input type="checkbox" checked={enabled} onChange={()=>void toggle()}/>开启桌面通知</label><button disabled={busy} onClick={()=>void demo()}>{busy?'处理中…':'模拟触发预警'}</button><button onClick={()=>mark(rows.map(r=>r.id))}>全部已读</button></div>
      <small>演示按钮会向已配置的群机器人发送一条明确标注的测试消息。</small>
      {error&&<p role="alert">{error}</p>}{delivery&&<p role="status">{delivery}</p>}
      {rows.length===0&&<p>暂无触发的预警。</p>}
      <div className="alert-list">{rows.map(row=><Link className={'alert-row '+row.level} key={row.id} to={row.href} onClick={()=>{mark([row.id]);setOpen(false)}}>
        <strong>{!read.includes(row.id)&&'● '}{row.demo&&'演示 · '}{row.name} {row.symbol}</strong><span>{row.reason}</span><small>{row.action}</small><time>{timestamp(row.as_of)}</time>
      </Link>)}</div>
      {notes.map(note=><p className="alert-note" key={note}>{note}</p>)}
    </section>}
    {toast&&<aside className="alert-toast" role="status"><button aria-label="关闭即时预警" onClick={()=>setToast(undefined)}>×</button><strong>{toast.demo?'演示预警':'新预警'} · {toast.name}</strong><p>{toast.reason}</p><Link to={toast.href} onClick={()=>{mark([toast.id]);setToast(undefined)}}>查看个股分析 →</Link></aside>}
  </div>;
}

export function AlertSettings() {
  const [url,setUrl]=useState(''),[info,setInfo]=useState<Item>(),[message,setMessage]=useState('');
  useEffect(()=>{api('/alerts/config').then(setInfo).catch(e=>setMessage(e.message))},[]);
  async function save(clear=false){
    try {setInfo(await api('/alerts/config',{webhook_url:clear?'':url},'PUT'));setUrl('');setMessage(clear?'已移除机器人地址':'已保存机器人地址')}catch(e){setMessage((e as Error).message)}
  }
  return <div className="alert-settings"><label>飞书 / 钉钉 Webhook 推送地址（可选）<input type="password" autoComplete="off" value={url} onChange={e=>setUrl(e.target.value)} placeholder={info?.webhook_configured?`已配置${info.webhook_provider}，输入新地址替换`:'https://…'}/></label><div className="toolbar"><button disabled={!url.trim()} onClick={()=>void save()}>保存地址</button><button disabled={!info?.webhook_configured} onClick={()=>void save(true)}>移除地址</button></div><small>仅保存在本地工作区数据库，不回显密钥。铃铛内的演示按钮可测试推送。</small>{message&&<p role="status">{message}</p>}</div>;
}
