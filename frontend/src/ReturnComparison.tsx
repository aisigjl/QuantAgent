import { ArrowLeftRight } from "lucide-react";
import { useState } from "react";
import {
  LineChart,
  Line,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Legend,
  CartesianGrid,
} from "recharts";
import { ChartTooltip } from "./ChartTooltip";
import type { Item } from "./api";
export default function ReturnComparison({ result }: { result: Item }) {
  const [money, M] = useState(false),
    scale = money ? result.capital : 100,
    unit = money ? "元" : "%";
  return (
    <section>
      <h3>策略与沪深 300 累计收益</h3>
      <button onClick={() => M(!money)}>
        <ArrowLeftRight aria-hidden="true" />单位 · {unit}</button>
      <div style={{ height: 245, minWidth: 0 }}>
        <ResponsiveContainer>
          <LineChart data={result.curve}>
            <CartesianGrid stroke="#EFECE4" vertical={false} />
            <XAxis dataKey="date" minTickGap={40} />
            <YAxis
              width={65}
              tickFormatter={(v) => (v * scale).toFixed(money ? 0 : 1) + unit}
            />
            <ChartTooltip formatter={(v) => (Number(v) * scale).toFixed(2) + unit} />
            <Legend />
            <Line
              name="策略"
              type="linear"
              dataKey="strategy"
              stroke="#8C4A32"
              dot={false}
              isAnimationActive={false}
            />
            <Line
              name="沪深 300"
              type="linear"
              dataKey="benchmark"
              stroke="#4B6B8A"
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
