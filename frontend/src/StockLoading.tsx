import { LoaderCircle } from "lucide-react";
import "./stock-header.css";
import "./stock-loading.css";

function lastName(symbol: string) {
  try {
    const last = JSON.parse(localStorage.getItem("quantagent.lastStockLabel") || "null");
    if (last?.symbol === symbol && typeof last.name === "string") return last.name;
  } catch {
    // The route still identifies the stock if browser storage is unavailable.
  }
}

export function ChartLoading() {
  return (
    <section className="panel loading-chart" aria-busy="true">
      <div className="section-title"><h2>日 K 线</h2></div>
      <div className="stock-placeholder chart-key" />
      <div className="chart-grid-placeholder" />
    </section>
  );
}

export function StockLoading({ symbol, name, error }: { symbol: string; name?: string; error?: string }) {
  const label = name || lastName(symbol);
  return (
    <div className="room">
      <section className="panel stock-overview">
        <div className="stock-name" role="status">
          <h2>{label || symbol}</h2>
          {label && label !== symbol && <span className="stock-symbol">{symbol}</span>}
          {!error && <span className="stock-loading-status"><LoaderCircle size={15} aria-hidden="true" />加载中</span>}
        </div>
        {error ? <p role="alert">{error}</p> : (
          <div aria-hidden="true">
            <div className="loading-quote"><i className="stock-placeholder" /><i className="stock-placeholder" /></div>
            <div className="loading-stats">
              {[1, 2, 3, 4].map(i => <div key={i}><i className="stock-placeholder" /><i className="stock-placeholder" /></div>)}
            </div>
          </div>
        )}
      </section>
      {!error && (
        <div className="room-grid" aria-hidden="true">
          <ChartLoading />
          <section className="panel loading-sidebar">
            <div className="stock-placeholder" />
            <div className="stock-placeholder" />
            <div className="stock-placeholder" />
            <div className="stock-placeholder" />
            <div className="stock-placeholder" />
            <div className="stock-placeholder" />
          </section>
        </div>
      )}
    </div>
  );
}
