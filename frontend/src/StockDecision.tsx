import { useEffect } from "react";
export function StockDecision({
  symbol,
  initialOpen = false,
}: {
  symbol: string;
  initialOpen?: boolean;
}) {
  const href = "/studio/stocks/" + encodeURIComponent(symbol);
  useEffect(() => {
    if (initialOpen) location.assign(href);
  }, [initialOpen, href]);
  return <a href={href}>个股作战室</a>;
}
