import {useEffect, useRef, useState} from "react";
import {api,type Item} from "./api";

const initial = {
  exclude_st:true, size:"", liquid:false, pe:"", roe:false, dividend:false,
  trend:"all", sort_by:"mcap_desc"
};
type Filter = typeof initial;
type Members = {
  rows: Item[]; fallback: Item[]; filtered_count:number; total_count:number;
  as_of:string; missing_amount_count:number; market_count:number; updating:boolean;
};

export function IndustryUniverse({value,onChange}:{value:Item[];onChange:(items:Item[])=>void}) {
  const [industries,setIndustries]=useState<Item[]>([]);
  const [industry,setIndustry]=useState("");
  const [filters,setFilters]=useState(initial);
  const [input,setInput]=useState(""),[query,setQuery]=useState("");
  const composing=useRef(false);
  const [expanded,setExpanded]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
  const [result,setResult]=useState<Members>();
  useEffect(()=>{
    let active=true;
    api("/universe/industries").then(data=>{if(active)setIndustries(data.industries)}).catch(e=>{if(active)setError(e.message)});
    return ()=>{active=false};
  },[]);
  useEffect(()=>{
    let live=true;
    let timer:ReturnType<typeof setTimeout>;
    setResult(undefined);setExpanded(false);setError("");setNotice("");
    if(!industry)return;
    const params=new URLSearchParams({q:query.trim().toLowerCase(), exclude_st:String(filters.exclude_st),sort_by:filters.sort_by,trend:filters.trend});
    if(filters.pe)params.set("max_pe",filters.pe);
    if(filters.roe)params.set("min_roe","10");
    if(filters.dividend)params.set("min_div","3");
    if(filters.liquid)params.set("min_amount","100000000");
    if(filters.size==="large")params.set("min_mcap","50000000000");
    if(filters.size==="mid"){params.set("min_mcap","10000000000");params.set("max_mcap","50000000000")}
    if(filters.size==="small")params.set("max_mcap","10000000000");
    async function load(){
      try {
        const data:Members=await api("/universe/industry/"+encodeURIComponent(industry)+"?"+params);
        if(!live)return;
        setResult(data);
        if(data.updating)timer=setTimeout(load,2500);
      } catch(e) {if(live)setError((e as Error).message)}
    }
    timer=setTimeout(load,120);
    return ()=>{live=false;clearTimeout(timer)};
  },[industry,filters,query]);

  function update<K extends keyof Filter>(key:K, field:Filter[K]){setFilters(previous=>({...previous,[key]:field}))}
  const selected=new Set(value.map(r=>r.symbol));
  const fallback=!!result&&!!query.trim()&&!result.rows.length;
  const candidates=result?(fallback?result.fallback:result.rows):[];
  function add(rows:Item[]) {
    const fresh=rows.filter(r=>!selected.has(r.symbol));
    const accepted=fresh.slice(0,Math.max(0,50-value.length));
    setNotice(fresh.length>accepted.length?"单次回测最多选择 50 只，已保留当前排序靠前的标的。":"");
    onChange([...value,...accepted]);
  }
  function reset(){setFilters(initial);setInput("");setQuery("")}
  return <section aria-label="行业成分筛选">
    <label>行业 <select value={industry} onChange={e=>{setIndustry(e.target.value);reset();onChange([])}}>
      <option value="">请选择行业</option>{industries.map(r=><option key={r.name} value={r.name}>{r.name}</option>)}
    </select></label>
    {industry&&<>
      <p>共 {industries.find(r=>r.name===industry)?.total_count} 只成分股{result&&" · 数据截至 "+result.as_of}</p>
      <div className="toolbar">
        <label><input type="checkbox" checked={filters.exclude_st} onChange={e=>update("exclude_st",e.target.checked)}/>剔除 ST / *ST 与停牌股</label>
        <label>市值分层<select value={filters.size} onChange={e=>update("size",e.target.value)}>
          <option value="">全部</option><option value="large">500 亿及以上 · 大盘</option><option value="mid">100–500 亿 · 中盘</option><option value="small">100 亿以下 · 小盘</option></select></label>
        <label><input type="checkbox" checked={filters.liquid} onChange={e=>update("liquid",e.target.checked)}/>20 日日均成交额 ≥ 1 亿</label>
        <label>正 PE(TTM) 上限<input style={{width:"7em"}} type="number" min="0" placeholder="不限" value={filters.pe} onChange={e=>update("pe",e.target.value)}/></label>
        <label><input type="checkbox" checked={filters.roe} onChange={e=>update("roe",e.target.checked)}/>ROE ≥ 10%</label>
        <label><input type="checkbox" checked={filters.dividend} onChange={e=>update("dividend",e.target.checked)}/>股息率 ≥ 3%</label>
        <label>量价趋势<select value={filters.trend} onChange={e=>update("trend",e.target.value)}><option value="all">全部</option><option value="strong">近 20 日强势 (&gt;0%)</option><option value="oversold">近 20 日超跌 (&lt;-10%)</option></select></label>
        <label>排序<select value={filters.sort_by} onChange={e=>update("sort_by",e.target.value)}><option value="mcap_desc">总市值降序</option><option value="return_desc">近 20 日涨跌降序</option><option value="pe_asc">PE 升序</option><option value="div_desc">股息率降序</option></select></label>
        <button type="button" onClick={reset}>重置筛选</button>
      </div>
      <label>筛选行业成分<input style={{width:280,maxWidth:"100%"}} value={input} placeholder="输入代码 / 名称 / 拼音筛选（无匹配时自动搜全市场）"
        onCompositionStart={()=>{composing.current=true}} onCompositionEnd={e=>{composing.current=false;setQuery(e.currentTarget.value)}}
        onChange={e=>{setInput(e.target.value);if(!composing.current)setQuery(e.target.value)}}/></label>
      {result&&<>
        <p role="status">符合条件 {result.filtered_count} / {result.total_count} 只{result.missing_amount_count>0&&` · ${result.missing_amount_count} 只缺少 20 日成交额${result.updating?"，正在补充":""}`}</p>
        {fallback&&<p>「{industry}」中无匹配，已从全市场 {result.market_count} 只标的中检索{result.fallback.length?"到以下候选":"，暂无匹配"}。</p>}
        <div className="toolbar">{(expanded?candidates:candidates.slice(0,20)).map(r=>
          <button type="button" key={r.symbol} aria-pressed={selected.has(r.symbol)} onClick={()=>selected.has(r.symbol)?onChange(value.filter(v=>v.symbol!==r.symbol)):add([r])}>
            {r.name} {r.symbol}{r.pe!=null&&<small> · PE {r.pe.toFixed(2)}</small>}
          </button>)}</div>
        {candidates.length>20&&<button type="button" onClick={()=>setExpanded(!expanded)}>{expanded?"收起":`展开全部（共 ${candidates.length} 只）`}</button>}
        <div className="toolbar">
          <button disabled={!result.rows.length} onClick={()=>add(result.rows)}>全选筛选结果（{result.filtered_count}只）</button>
          <button disabled={!result.rows.length} onClick={()=>add([...result.rows].sort((a,b)=>(b.mcap??-1)-(a.mcap??-1)).slice(0,10))}>快选前 10 龙头</button>
          <button disabled={!result.rows.length} onClick={()=>add(result.rows.slice(0,20))}>Top 20 快选</button>
          <button onClick={()=>{onChange([]);setNotice("")}}>清空已选</button>
        </div></>}
      {!result&&!error&&<small role="status">正在读取行业成分…</small>}
    </>}
    {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
  </section>;
}
