import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, BellCheck, CheckCheck, Eye, EyeOff, SendHorizontal, X } from 'lucide-react';
import { MetricHelp } from './MetricHelp';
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

async function trackDelivery(delivery: Item, report: (message: string) => void) {
  report(delivery.message);
  for (let i = 0; i < 6 && delivery.status === 'queued'; i++) {
    await new Promise(resolve => setTimeout(resolve, 2000));
    delivery = await api('/alerts/deliveries/' + delivery.id);
    report(delivery.message);
  }
  return delivery.status;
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
  const [autoDelivery, setAutoDelivery] = useState('');
  useEffect(() => { if (open && toast) setToast(undefined); }, [open, toast]);
  const enabledRef = useRef(false);
  useEffect(()=>{ enabledRef.current=enabled; },[enabled]);
  useEffect(()=>{
    let alive=true;
    const ready=api('/alerts/config').then(c=>{if(alive){setEnabled(c.desktop_enabled);enabledRef.current=c.desktop_enabled}}).catch(e=>{if(alive)setError(e.message)});
    async function refresh() {
      if (document.visibilityState !== 'visible') return;
      try {
        const result=await api('/alerts/scan', {});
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
        if (result.delivery) {
          await trackDelivery(result.delivery, message => { if (alive) setAutoDelivery(message); });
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
      await trackDelivery(result.delivery, setDelivery);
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
            {autoDelivery && <div className="alert-delivery" role="status">{autoDelivery}</div>}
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

function WebhookField({ length, draft, disabled, onEdit }: {
  length: number;
  draft: string | null;
  disabled: boolean;
  onEdit: (value: string | null) => void;
}) {
  const [visible, setVisible] = useState(false);
  const [active, setActive] = useState(false);
  const [saved, setSaved] = useState<string>();
  const [failed, setFailed] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const activate = () => {
    setActive(true);
    setFailed(false);
  };
  const close = () => {
    setActive(false);
    setVisible(false);
    setSaved(undefined);
    setFailed(false);
  };
  useEffect(() => {
    if (disabled) close();
  }, [disabled]);
  useEffect(() => {
    if (!active || !length || draft !== null || disabled) return;
    let cancelled = false;
    api('/alerts/config/webhook', {}).then(({webhook_url}) => {
      if (cancelled) return;
      const el = input.current;
      if (el && document.activeElement === el) {
        const {selectionStart, selectionEnd} = el;
        el.value = webhook_url;
        el.setSelectionRange(selectionStart, selectionEnd);
      }
      setSaved(webhook_url);
    }).catch(() => {
      if (!cancelled) {
        setActive(false);
        setFailed(true);
        setVisible(false);
      }
    });
    return () => { cancelled = true; };
  }, [active, length, draft, disabled]);

  const masked = draft === null && saved === undefined && length > 0;
  const value = draft ?? saved ?? '•'.repeat(length);
  const revealed = visible && !masked;
  return <div className="webhook-field" onBlur={e => {
    if (!e.currentTarget.contains(e.relatedTarget)) close();
  }}>
    <input ref={input} id="robot-webhook" type={revealed ? 'text' : 'password'}
      autoComplete="new-password" autoCapitalize="none" spellCheck={false}
      value={value} disabled={disabled} placeholder="请粘贴飞书或钉钉群机器人的 Webhook 地址"
      onFocus={activate} onClick={() => { if (failed) activate(); }}
      onPaste={e => {
        const pasted = e.clipboardData.getData('text').trim();
        if (!pasted.startsWith('https://')) return;
        e.preventDefault();
        setSaved(undefined);
        setFailed(false);
        onEdit(pasted);
      }}
      onChange={e => {
        // A fast paste can beat the local read. Never save mask characters as an address.
        const next = masked ? e.target.value.replaceAll('•', '') : e.target.value;
        onEdit(next);
        setFailed(false);
        setSaved(undefined);
      }}
      onKeyDown={e => {
        if (e.key === 'Escape') {
          onEdit(null);
          e.currentTarget.blur();
        }
      }} />
    <button type="button" className="webhook-eye" aria-label={revealed ? '隐藏地址' : '显示地址'}
      aria-controls="robot-webhook" disabled={disabled || !value}
      onClick={() => { activate(); setVisible(!visible); }}>
      {revealed ? <Eye aria-hidden="true" /> : <EyeOff aria-hidden="true" />}
    </button>
    {failed && <small role="alert">地址读取失败，请重新点击输入框或粘贴新地址。</small>}
  </div>;
}

export function AlertSettings() {
  const [url, setUrl] = useState<string | null>(null);
  const [info, setInfo] = useState<Item>();
  const [message, setMessage] = useState('');
  const [error, setError] = useState(false);
  const [busy, setBusy] = useState<'save' | 'clear' | 'test' | 'toggle'>();
  useEffect(() => {
    api('/alerts/config').then(setInfo).catch(() => {
      setError(true);
      setMessage('无法读取群机器人配置，请刷新重试。');
    });
  }, []);

  async function perform(action: 'save' | 'clear' | 'test' | 'toggle') {
    if (busy) return;
    setBusy(action);
    setMessage('');
    setError(false);
    try {
      if (action === 'test') {
        const { delivery } = await api('/alerts/test-push', {});
        const status = await trackDelivery(delivery, setMessage);
        setError(status === 'failed' || status === 'not_configured');
        if (status === 'queued') setMessage('仍在排队，请稍后查看群消息。');
      } else if (action === 'toggle') {
        setInfo(await api('/alerts/config', { auto_enabled: !info?.auto_enabled }, 'PUT'));
      } else {
        if (action === 'save' && !url?.trim()) return;
        const config = await api('/alerts/config', { webhook_url: action === 'clear' ? '' : url?.trim() }, 'PUT');
        setInfo(config);
        setUrl(null);
        setMessage(action === 'clear' ? '已移除配置' : '已保存配置');
      }
    } catch {
      setError(true);
      setMessage(action === 'test' ? '暂未确认投递结果，请查看群消息。'
        : action === 'toggle' ? '自动推送设置未更新，请稍后重试。'
        : action === 'clear' ? '未能移除配置，请稍后重试。' : '保存失败，请检查 Webhook 地址和服务连接。');
    } finally {
      setBusy(undefined);
    }
  }

  const configured = info?.webhook_configured;
  return <div className="alert-settings">
    <div className="notification-heading">
      <h3><Bell aria-hidden="true" />外部预警通知（可选）
        <MetricHelp name="外部预警通知" icon="info"
          description="开启后，浏览 QuantAgent 时每分钟检查一次持仓和自选股。发现风险时，群里会收到股票名称、提醒原因和时间。" />
      </h3>
      <div className="notification-state">
        {info && <span className="pill">{configured ? '已配置' + info.webhook_provider : '未配置'}</span>}
        <label><input type="checkbox" role="switch" checked={!!info?.auto_enabled}
          disabled={!!busy || (!configured && !info?.auto_enabled)} onChange={() => perform('toggle')} />自动推送</label>
      </div>
    </div>
    <p>通过飞书或钉钉群机器人接收持仓风险、止损及重大事件提醒。</p>
    <label htmlFor="robot-webhook">群机器人 Webhook 地址</label>
    <div className="notification-form">
      <WebhookField length={info?.webhook_length ?? 0} draft={url} disabled={!!busy || !info}
        onEdit={value => { setUrl(value); setError(false); setMessage(''); }} />
      <div className="notification-actions">
        <button className="primary" disabled={!!busy || !url?.trim()} onClick={() => perform('save')}>
          {busy === 'save' ? '保存中…' : '保存配置'}
        </button>
        <button disabled={!!busy || !configured} onClick={() => perform('clear')}>
          {busy === 'clear' ? '移除中…' : '移除配置'}
        </button>
        <button disabled={!!busy || !configured || url !== null} onClick={() => perform('test')}>
          <SendHorizontal aria-hidden="true" />{busy === 'test' ? '发送中…' : '发送测试消息'}
        </button>
      </div>
    </div>
    {message && <div className="notification-result" role={error ? 'alert' : 'status'}>{message}</div>}
  </div>;
}
