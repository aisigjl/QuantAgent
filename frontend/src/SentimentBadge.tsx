import { HoverTip } from "./HoverTip";
import type { Item } from './api';
export function SentimentBadge({ item }: { item: Item }) {
  if (!item.sentiment_label) return null;
  const color = item.sentiment_score > 0 ? '#8C4A32' : item.sentiment_score < 0 ? '#426452' : '#77716a';
  return <HoverTip as="span" className="pill" style={{color}} tip={item.sentiment_method}>{item.sentiment_label} {item.sentiment_score > 0 ? '+' : ''}{item.sentiment_score}</HoverTip>;
}
export function SentimentMeter({ value }: { value: Item | undefined }) {
  const score = value?.score;
  const available = Number.isFinite(score) && value?.count > 0;
  return (
    <div className="stock-stat">
      <div className="stat-name">新闻倾向{available && ` · ${value?.count} 条`}</div>
      <div className="stat-value news-tone">
        {available ? <>
          <strong>{score > 0 ? "偏正面" : score < 0 ? "偏负面" : "中性"}</strong>
          <b className={score > 0 ? "gain" : score < 0 ? "loss" : undefined}>
            {score > 0 ? "+" : ""}{score.toFixed(2)}
          </b>
          <span className="tone-scale" role="meter" aria-label="新闻标题平均分"
            aria-valuemin={-100} aria-valuemax={100} aria-valuenow={score}>
            −<span className="tone-track"><span style={{ left: `${50 + score / 2}%` }} /></span>+
          </span>
        </> : <span className="stat-note">暂无数据</span>}
      </div>
    </div>
  );
}
