import { createElement, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { ComponentPropsWithoutRef, PointerEvent as ReactPointerEvent, ReactNode } from "react";
import { createPortal } from "react-dom";

const gap = 10;
const margin = 8;

export function TipBubble({ anchor, children, id, chart = false }: {
  anchor: () => DOMRect;
  children: ReactNode;
  id?: string;
  chart?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const tip = ref.current!;
    const place = () => {
      const rect = anchor();
      const center = rect.left + rect.width / 2;
      const viewport = document.documentElement;
      const { width, height } = tip.getBoundingClientRect();
      const left = Math.max(margin, Math.min(center - width / 2, viewport.clientWidth - width - margin));
      const above = rect.top - gap - height;
      const below = rect.bottom + gap;
      const flip = above < 0;
      tip.dataset.side = flip ? "bottom" : "top";
      tip.style.left = left + "px";
      const lastTop = Math.max(0, viewport.clientHeight - height - margin);
      tip.style.top = (flip ? Math.min(below, lastTop) : above) + "px";
      // The arrow stays on the trigger even when the bubble shifts at the viewport edges.
      tip.style.setProperty("--tip-x", Math.max(12, Math.min(center - left, width - 12)) + "px");
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(tip);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("scroll", place, true);
      observer.disconnect();
    };
  }, [anchor]);
  return <div ref={ref} id={id} role="tooltip" className={chart ? "metric-tip chart-tooltip" : "metric-tip"}>
    {children}
  </div>;
}

// Keep the trigger's native element so table cells, labels and buttons retain their layout.
type Trigger = "button" | "span" | "kbd" | "th" | "td";
export function HoverTip<T extends Trigger>({ as, tip, ...props }: {
  as: T;
  tip?: ReactNode;
} & ComponentPropsWithoutRef<T>) {
  const id = useId();
  const [target, setTarget] = useState<HTMLElement | null>(null);
  const close = () => setTarget(null);
  useEffect(() => {
    if (!target) return;
    const outside = (e: PointerEvent) => {
      if (!target.contains(e.target as Node)) close();
    };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    // Tab may scroll a newly focused control into view before the next paint.
    const scroll = () => {
      const rect = target.getBoundingClientRect();
      if (!target.matches(":focus-visible") || rect.bottom < 0 || rect.top > window.innerHeight) close();
    };
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", close);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      window.removeEventListener("scroll", scroll, true);
      window.removeEventListener("resize", close);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [target]);

  return <>
    {createElement(as, {
      ...props,
      "aria-describedby": target && tip ? id : undefined,
      onPointerEnter: (e: ReactPointerEvent<HTMLElement>) => {
        if (tip && e.pointerType !== "touch") setTarget(e.currentTarget);
      },
      onPointerLeave: (e: ReactPointerEvent) => { if (e.pointerType !== "touch") close(); },
      onFocus: (e: React.FocusEvent<HTMLElement>) => {
        if (tip && e.currentTarget.matches(":focus-visible")) setTarget(e.currentTarget);
      },
      onBlur: close,
      onClick: props.onClick ?? (as === "button" && tip
        ? (e: React.MouseEvent<HTMLElement>) => setTarget(e.currentTarget)
        : undefined),
    })}
    {target && tip && createPortal(
      <TipBubble id={id} anchor={() => target.getBoundingClientRect()}>{tip}</TipBubble>,
      document.body,
    )}
  </>;
}
