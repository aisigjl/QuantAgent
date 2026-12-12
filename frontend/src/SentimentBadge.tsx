import { HoverTip } from "./HoverTip";
import type { Item } from './api';
export function SentimentBadge({ item }: { item: Item }) {
  if (!item.sentiment_label) return null;
  const color = item.sentiment_score > 0 ? '#8C4A32' : item.sentiment_score < 0 ? '#426452' : '#77716a';
  return <HoverTip as="span" className="pill" style={{color}} tip={item.sentiment_method}>{item.sentiment_label} {item.sentiment_score > 0 ? '+' : ''}{item.sentiment_score}</HoverTip>;
}
export function SentimentMeter({ value }: { value: Item | undefined }) {
  return <div><label>舆情情绪温度计 · {value?.label || '暂无样本'} {value?.score == null ? '' : value.score.toFixed(2)}<progress aria-label="新闻情感得分" max={200} value={(value?.score ?? 0) + 100} style={{accentColor:'#8C4A32'}} /></label><small>{value?.count || 0} 条 · {value?.basis || '缺少可核验新闻'}</small></div>;
}
