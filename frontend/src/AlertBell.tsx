import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, BellCheck, CheckCheck, X } from 'lucide-react';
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
  const [scannedAt, setScannedAt] = useState('');
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const closeTimer = useRef<number | undefined>(undefined);
  const mouseInside = useRef(false);

  function cancelClose() {
    window.clearTimeout(closeTimer.current);
  }
  function dismiss() {
    cancelClose();
    setOpen(false);
  }
  useEffect(() => {
    if (!open) return;
    function outside(event: Event) {
      if (!root.current?.contains(event.target as Node)) dismiss();
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      if (root.current?.contains(document.activeElement)) trigger.current?.focus();
      dismiss();
    }
    document.addEventListener('pointerdown', outside);
    document.addEventListener('focusin', outside);
    document.addEventListener('keydown', escape);
    return () => {
      cancelClose();
      document.removeEventListener('pointerdown', outside);
      document.removeEventListener('focusin', outside);
      document.removeEventListener('keydown', escape);
    };
  }, [open]);
  const [notes, setNotes] = useState<string[]>([]), [read, setRead] = useState<string[]>(()=>stored(readKey));
  const [enabled, setEnabled] = useState(false), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Item>(), [delivery, setDelivery] = useState('');
  useEffect(() => { if (open && toast) setToast(undefined); }, [open, toast]);
  const enabledRef = useRef(false);
  useEffect(()=>{ enabledRef.current=enabled; },[enabled]);
  useEffect(()=>{
    let alive=true;
    const ready=api('/alerts/config').then(c=>{if(alive){setEnabled(c.desktop_enabled);enabledRef.current=c.desktop_enabled}}).catch(e=>{if(alive)setError(e.message)});
    async function refresh() {
      try {
        const result=await api('/alerts');
        if(!alive)return;
        setScannedAt(result.scanned_at);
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
  return <>
    <div className="alert-bell" ref={root}
      onPointerEnter={event => {
        mouseInside.current = event.pointerType === 'mouse';
        cancelClose();
      }}
      onPointerLeave={event => {
        mouseInside.current = false;
        if (event.pointerType === 'mouse' && open) {
          cancelClose();
          closeTimer.current = window.setTimeout(dismiss, 150);
        }
      }}>
      <button className="alert-trigger" ref={trigger} aria-label={`预警，${unread} 条未读`}
        aria-expanded={open} aria-controls={open ? 'alert-center' : undefined}
        onPointerEnter={event => { if (event.pointerType === 'mouse') setOpen(true); }}
        onClick={event => {
          // A mouse click follows hover. Touch and keyboard instead toggle the disclosure.
          cancelClose();
          setOpen(event.detail > 0 && mouseInside.current ? true : !open);
        }}>
        <Bell aria-hidden="true" />
        {unread > 0 && <span className="alert-count">{unread > 99 ? '99+' : unread}</span>}
      </button>
      {open && <div className="alert-anchor">
        <section className="alert-popover" id="alert-center" aria-label="预警中心">
          <div className="alert-heading">
            <h2>预警中心</h2>
            {unread > 0 && <span>{unread} 条未读</span>}
            <button className="alert-read" disabled={!unread} onClick={() => mark(rows.map(r => r.id))}>
              <CheckCheck aria-hidden="true" />全部已读
            </button>
            <button className="alert-close" aria-label="关闭预警面板" onClick={() => { dismiss(); trigger.current?.focus(); }}>
              <X aria-hidden="true" />
            </button>
          </div>
          <div className="alert-scope">
            <div><strong>人民币持仓与自选股</strong>
              {scannedAt && <time dateTime={scannedAt}>上次扫描 {new Date(scannedAt).toLocaleTimeString('zh-CN', {timeZone:'Asia/Shanghai',hour12:false})}</time>}
            </div>
            页面可见时每分钟检查价格、仓位和已同步的公告。暂不支持港美股，关闭页面后停止扫描。
          </div>
          <div className="alert-list">
            {rows.length === 0 && !error && <div className="alert-empty">
              <BellCheck aria-hidden="true" />
              {scannedAt ? '暂无触发的预警' : '正在扫描…'}
            </div>}
            {rows.map(row => <Link className={'alert-row ' + row.level} key={row.id} to={row.href}
              onClick={() => { mark([row.id]); dismiss(); }}>
              <strong>{!read.includes(row.id) && <span className="alert-dot" aria-label="未读" role="img" />}
                {row.demo && '演示 · '}{row.name} {row.symbol}</strong>
              <span>{row.reason}</span><small>{row.action}</small><time>{timestamp(row.as_of)}</time>
            </Link>)}
            {notes.map(note => <div className="alert-note" key={note}>{note}</div>)}
          </div>
          <div className="alert-footer">
            <div className="alert-controls">
              <label><input type="checkbox" checked={enabled} onChange={() => void toggle()} />开启桌面通知</label>
              <button disabled={busy} onClick={() => void demo()} aria-describedby="alert-demo-hint">
                {busy ? '处理中…' : '模拟触发预警'}
              </button>
            </div>
            <small id="alert-demo-hint">已配置群机器人时，模拟触发会向群内发送一条测试消息。</small>
            {error && <div role="alert">{error}</div>}
            {delivery && <div className="alert-delivery" role="status">{delivery}</div>}
          </div>
        </section>
      </div>}
    </div>
    {!open && toast && <aside className="alert-toast" role="status">
      <button aria-label="关闭即时预警" onClick={() => setToast(undefined)}><X aria-hidden="true" /></button>
      <strong>{toast.demo ? '演示预警' : '新预警'} · {toast.name}</strong>
      <p>{toast.reason}</p>
      <Link to={toast.href} onClick={() => { mark([toast.id]); setToast(undefined); }}>查看个股分析 →</Link>
    </aside>}
  </>;
}

export function AlertSettings() {
  const [url,setUrl]=useState(''),[info,setInfo]=useState<Item>(),[message,setMessage]=useState('');
  useEffect(()=>{api('/alerts/config').then(setInfo).catch(e=>setMessage(e.message))},[]);
  async function save(clear=false){
    try {setInfo(await api('/alerts/config',{webhook_url:clear?'':url},'PUT'));setUrl('');setMessage(clear?'已移除机器人地址':'已保存机器人地址')}catch(e){setMessage((e as Error).message)}
  }
  return <div className="alert-settings"><label>飞书 / 钉钉 Webhook 推送地址（可选）<input type="password" autoComplete="off" value={url} onChange={e=>setUrl(e.target.value)} placeholder={info?.webhook_configured?`已配置${info.webhook_provider}，输入新地址替换`:'https://…'}/></label><div className="toolbar"><button disabled={!url.trim()} onClick={()=>void save()}>保存地址</button><button disabled={!info?.webhook_configured} onClick={()=>void save(true)}>移除地址</button></div><small>仅保存在本地工作区数据库，不回显密钥。铃铛内的演示按钮可测试推送。</small>{message&&<p role="status">{message}</p>}</div>;
}
