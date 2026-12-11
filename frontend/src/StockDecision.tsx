import { useEffect } from "react";
export function StockDecision({
  symbol,
  initialOpen = false,
}: {
  symbol: string;
  initialOpen?: boolean;
}) {
  const href = "/?stock=" + encodeURIComponent(symbol);
  useEffect(() => {
    if (initialOpen) window.top?.location.assign(href);
  }, [initialOpen, href]);
  return <a target="_top" href={href}>个股作战室</a>;
}
