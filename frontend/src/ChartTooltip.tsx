import { useRef, type ReactNode } from "react";
import { DefaultTooltipContent, Tooltip, type TooltipContentProps, type TooltipValueType } from "recharts";
import { TipBubble } from "./HoverTip";

type ChartData = TooltipContentProps<TooltipValueType, string | number>;

export function ChartTooltip({ content, formatter }: {
  content?: (data: ChartData) => ReactNode;
  formatter?: ChartData["formatter"];
}) {
  const origin = useRef<HTMLSpanElement>(null);
  // Keep Recharts' wrapper at the chart origin. The selected point is relative to it.
  return <Tooltip isAnimationActive={false} wrapperStyle={{transform: "none"}}
    content={data => {
      const { coordinate, active, payload } = data;
      if (!active || !coordinate || !payload.length) return null;
      return <>
        <span ref={origin} style={{position: "absolute", top: 0, left: 0}} />
        <TipBubble chart anchor={() => {
          const rect = origin.current!.getBoundingClientRect();
          return new DOMRect(rect.left + coordinate.x, rect.top + coordinate.y, 0, 0);
        }}>
          {content ? content(data) : <DefaultTooltipContent {...data} formatter={formatter}
            contentStyle={{background: "none", border: "none", padding: 0, whiteSpace: "normal"}} />}
        </TipBubble>
      </>;
    }}
  />;
}
