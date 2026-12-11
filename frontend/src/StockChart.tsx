import { useEffect, useRef, useState } from "react";
import {
  createChart,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  ColorType,
  LineStyle,
  createSeriesMarkers,
  type ISeriesApi,
  type SeriesMarker,
  type Time,
} from "lightweight-charts";
import type { Item } from "./api";
export default function StockChart({
  pack,
  entry,
  stop,
  tranches,
}: {
  pack: Item;
  entry: number;
  stop: number;
  tranches?: Item[];
}) {
  const host = useRef<HTMLDivElement>(null),
    series = useRef<ISeriesApi<"Candlestick"> | null>(null),
    [markers, mark] = useState(false);
  const rows: Item[] = pack.candles || [];
  useEffect(() => {
    if (!host.current || !rows.length) return;
    const style = getComputedStyle(host.current),
      up = style.getPropertyValue("--quote-gain").trim() || "#C83E31",
      down = style.getPropertyValue("--quote-loss").trim() || "#2B6E4F";
    const chart = createChart(host.current, {
      autoSize: true,
      layout: {
        background: { type: ColorType.Solid, color: "#FFFFFF" },
        textColor: "#5C564E",
      },
      grid: {
        vertLines: { color: "#EFECE4" },
        horzLines: { color: "#EFECE4" },
      },
      localization: { locale: "zh-CN" },
      rightPriceScale: { scaleMargins: { top: 0.12, bottom: 0.25 } },
    });
    const candles = chart.addSeries(CandlestickSeries, {
      upColor: up,
      downColor: down,
      borderVisible: false,
      wickUpColor: up,
      wickDownColor: down,
      lastValueVisible: false,
      priceLineVisible: false,
    });
    series.current = candles;
    candles.setData(
      rows.map((b) => ({
        time: b.date,
        open: b.open,
        high: b.high,
        low: b.low,
        close: b.close,
      })),
    );
    const volume = chart.addSeries(HistogramSeries, {
      priceScaleId: "volume",
      priceFormat: { type: "volume" },
      lastValueVisible: false,
      priceLineVisible: false,
    });
    volume
      .priceScale()
      .applyOptions({ scaleMargins: { top: 0.84, bottom: 0 } });
    volume.setData(
      rows.map((b) => ({
        time: b.date,
        value: b.volume,
        color: b.close >= b.open ? up : down,
      })),
    );
    for (const [k, c] of [
      ["ma5", "#C58B2B"],
      ["ma10", "#3A8F6E"],
      ["ma20", "#A65B3F"],
      ["ma60", "#4B6B8A"],
    ])
      chart
        .addSeries(LineSeries, {
          color: c,
          lineWidth: 1,
          lastValueVisible: false,
          priceLineVisible: false,
        })
        .setData(
          rows
            .filter((b) => b[k] != null)
            .map((b) => ({ time: b.date, value: b[k] })),
        );
    if (markers) {
      const dates = new Set(pack.analogues.dates);
      createSeriesMarkers(
        candles,
        rows
          .filter((b) => dates.has(b.date))
          .map(
            (b) =>
              ({
                time: b.date,
                position: "belowBar",
                shape: "circle",
                color: "#e6bb65",
                size: 0.6,
              }) as SeriesMarker<Time>,
          ),
      );
    }
    chart.timeScale().fitContent();
    return () => {
      series.current = null;
      chart.remove();
    };
  }, [rows, markers, pack]);
  const breakouts = [pack.technical.ma60, pack.technical.high_20d].filter(
    (v) => v > pack.quote.price,
  );
  const confirms = Array.from(new Set<number>(breakouts))
    .sort((a, b) => a - b)
    .join(",");
  useEffect(() => {
    const s = series.current;
    if (!s) return;
    const create = (
      price: number,
      title: string,
      color: string,
      lineStyle: LineStyle,
    ) =>
      s.createPriceLine({
        price,
        title,
        color,
        lineStyle,
        lineWidth: 1,
        axisLabelVisible: true,
      });
    const marks: {
      price: number;
      title: string;
      color: string;
      style: LineStyle;
    }[] = [];
    function add(
      price: number,
      title: string,
      color: string,
      style: LineStyle,
    ) {
      if (!(price > 0)) return;
      const near = marks.find((m) => Math.abs(m.price - price) / price < 0.012);
      if (near) {
        near.title += " / " + title;
        return;
      }
      marks.push({ price, title, color, style });
    }
    add(stop, "止损", "#B9382C", LineStyle.Solid);
    add(pack.quote.price, "现价", "#5C564E", LineStyle.Dotted);
    if (tranches?.length)
      tranches.forEach((t, i) =>
        add(t.price, "第 " + (i + 1) + " 档", "#3A8F6E", LineStyle.Dashed),
      );
    else add(entry, "买入参考", "#3A8F6E", LineStyle.Dashed);
    confirms
      .split(",")
      .map(Number)
      .forEach((v) => add(v, "突破确认", "#4B6B8A", LineStyle.Dashed));
    const lines = marks.map((m) => create(m.price, m.title, m.color, m.style));
    return () => {
      if (series.current === s) lines.forEach((l) => s.removePriceLine(l));
    };
  }, [entry, stop, tranches, confirms, markers, rows, pack]);
  return (
    <section className="panel price-chart">
      <div className="section-title">
        <h2>日 K 线</h2>
        <label>
          <input
            type="checkbox"
            checked={markers}
            onChange={(e) => mark(e.target.checked)}
          />
          标出相似日
        </label>
      </div>
      <small>
        {pack.chart_basis} · {rows.length} 个交易日　
        <span style={{ color: "#A65B3F" }}>MA20</span>　
        <span style={{ color: "#4B6B8A" }}>MA60</span>
      </small>
      <div className="candle-host" ref={host} />
      <small>
        买入参考 {entry.toFixed(2)} · 止损 {stop.toFixed(2)}
        {confirms
          ? " · 突破确认 " +
            confirms
              .split(",")
              .map((v) => Number(v).toFixed(2))
              .join(" / ")
          : ""}
        　
        <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">
          TradingView Lightweight Charts™
        </a>
      </small>
    </section>
  );
}
