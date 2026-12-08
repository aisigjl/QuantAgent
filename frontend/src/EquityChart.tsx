import type {Item} from './main';

export function EquityChart({rows,label='扣费权益曲线'}:{rows:Item[];label?:string}){
  if(!rows?.length)return null;
  const values=rows.map(r=>Number(r.equity)),lo=Math.min(...values),hi=Math.max(...values),span=hi-lo||1;
  const points=values.map((v,i)=>`${10+i*580/Math.max(1,values.length-1)},${140-(v-lo)*120/span}`).join(' ');
  return <figure className="equity-chart"><svg role="img" aria-label={label} viewBox="0 0 600 160"><line x1="10" y1="145" x2="590" y2="145" stroke="#697568"/><polyline fill="none" stroke="#39D353" strokeWidth="2" points={points}/></svg><figcaption>{rows[0].date} → {rows.at(-1)?.date} · 权益 {lo.toFixed(2)}—{hi.toFixed(2)} 元</figcaption></figure>;
}
