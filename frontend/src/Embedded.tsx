import { useEffect, useRef } from "react";
import { StockRoom } from "./StockRoom";
import StrategyLab from "./StrategyLab";
import { PersonalAssets } from "./PersonalAssets";
import { SkillCenter } from "./SkillCenter";
import "./warm.css";

export default function Embedded() {
  const ref = useRef<HTMLElement>(null);
  const [page, symbol] = location.pathname.split("/").slice(2);
  useEffect(() => {
    const observer = new ResizeObserver(() => parent.postMessage(
      {type: "quant-height", height: ref.current!.offsetHeight + 8}, location.origin));
    observer.observe(ref.current!);
    return () => observer.disconnect();
  }, []);
  return <main className="workspace" ref={ref}>
    {page === "stock" && <StockRoom symbol={symbol}/>}
    {page === "assets" && <PersonalAssets/>}
    {page === "lab" && <StrategyLab/>}
    {page === "skills" && <SkillCenter/>}
  </main>;
}
