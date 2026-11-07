"""
回测引擎 (Backtest Engine)
-------------------------
提供一个简单的历史数据回测沙盒环境。
Agent 的决策可以在历史数据上进行模拟执行，评估策略表现。

核心功能：
- 基于历史 K 线数据模拟交易
- 支持买入/卖出信号执行
- 计算收益率、最大回撤、夏普比率等绩效指标
- 生成回测报告
"""
from datetime import datetime
from typing import Optional

import pandas as pd
import numpy as np
from pydantic import BaseModel, Field


# ============================================================
# 数据模型
# ============================================================

class Trade(BaseModel):
    """单笔交易记录"""
    date: str
    action: str            # BUY / SELL
    price: float
    shares: int
    cash_flow: float       # 正=卖出收入，负=买入支出
    position_after: int
    cash_after: float
    total_value_after: float
    signal_date: str | None = None  # 触发该交易的信号日期；强制平仓时为空


class BacktestResult(BaseModel):
    """回测结果"""
    ticker: str
    start_date: str
    end_date: str
    initial_capital: float
    final_value: float
    total_return_pct: float
    annualized_return_pct: float
    max_drawdown_pct: float
    sharpe_ratio: float
    win_rate_pct: float
    total_trades: int
    trades: list[Trade] = Field(default_factory=list)


# ============================================================
# 简单策略（用于演示回测）
# ============================================================

class SimpleMACrossoverStrategy:
    """
    简单的均线交叉策略（示例用）：
    - MA5 上穿 MA20 → 买入
    - MA5 下穿 MA20 → 卖出
    """

    def __init__(self, short_window: int = 5, long_window: int = 20):
        self.short_window = short_window
        self.long_window = long_window

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        """在 DataFrame 上生成信号列"""
        df = df.copy()
        close = df["close"].values
        short_ma = pd.Series(close).rolling(self.short_window).mean()
        long_ma = pd.Series(close).rolling(self.long_window).mean()

        df["short_ma"] = short_ma.round(4)
        df["long_ma"] = long_ma.round(4)
        df["signal"] = 0
        # 金叉: 短期均线从下方向上穿过长期均线
        df.loc[
            (short_ma > long_ma) & (short_ma.shift(1) <= long_ma.shift(1)),
            "signal",
        ] = 1
        # 死叉: 短期均线从上方向下穿过长期均线
        df.loc[
            (short_ma < long_ma) & (short_ma.shift(1) >= long_ma.shift(1)),
            "signal",
        ] = -1
        return df


# ============================================================
# 回测引擎
# ============================================================

class Backtester:
    """
    历史数据回测引擎。

    模拟在历史 K 线数据上执行交易策略，使用"下一根K线开盘价成交"的保守假设。
    包含滑点和手续费模拟。
    """

    def __init__(
        self,
        initial_capital: float = 100_000.0,
        commission_rate: float = 0.0003,  # 万分之三（A股印花税+佣金）
        slippage: float = 0.001,           # 千分之一滑点
    ):
        if initial_capital <= 0:
            raise ValueError("initial_capital 必须大于 0")
        if commission_rate < 0:
            raise ValueError("commission_rate 不能为负数")
        if slippage < 0:
            raise ValueError("slippage 不能为负数")
        self.initial_capital = initial_capital
        self.commission_rate = commission_rate
        self.slippage = slippage
        self.trades: list[Trade] = []

    def run(
        self,
        ticker: str,
        data_json: list[dict],
        signals: pd.DataFrame | list[int],
    ) -> BacktestResult:
        """
        运行回测。

        Args:
            ticker:     股票代码
            data_json:  由 fetch_historical_data 返回的 K 线数据
            signals:    交易信号列表 (1=买入, -1=卖出, 0=持有) 或包含 signal 列的 DataFrame

        Returns:
            BacktestResult 对象
        """
        # ---------- 数据准备 ----------
        df = pd.DataFrame(data_json)

        if df.empty:
            raise ValueError("data_json 不能为空")
        required_columns = {"open", "close"}
        missing_columns = required_columns.difference(df.columns)
        if missing_columns:
            raise ValueError(f"数据中缺少字段: {', '.join(sorted(missing_columns))}")

        if isinstance(signals, pd.DataFrame) and "signal" in signals.columns:
            sig_array = signals["signal"].values
        else:
            sig_array = np.array(signals)

        # 信号与 K 线必须逐日对齐；静默截断会掩盖策略/数据错位。
        if len(sig_array) != len(df):
            raise ValueError(
                f"信号长度 ({len(sig_array)}) 与 K 线长度 ({len(df)}) 不一致"
            )

        # ---------- 模拟交易 ----------
        cash = self.initial_capital
        position = 0
        self.trades: list[Trade] = []
        portfolio_values: list[float] = []

        opens = df["open"].values
        closes = df["close"].values
        dates = df["date"].values if "date" in df.columns else df.index.astype(str)

        for i in range(len(sig_array)):
            # t-1 日收盘后才能得到完整日线信号，因此最早在 t 日开盘成交。
            signal = int(sig_array[i - 1]) if i > 0 else 0
            exec_open = float(opens[i])
            close_price = float(closes[i])
            date_str = str(dates[i])
            signal_date = str(dates[i - 1]) if i > 0 else None

            if signal == 1 and position == 0:
                # ---- 买入 ----
                exec_price = exec_open * (1 + self.slippage)
                # 佣金也属于买入成本，避免买入后现金变成负数。
                max_shares = int(cash / (exec_price * (1 + self.commission_rate)))
                if max_shares > 0:
                    cost = max_shares * exec_price
                    commission = cost * self.commission_rate
                    total_cost = cost + commission
                    cash -= total_cost
                    position = max_shares

                    self.trades.append(Trade(
                        date=date_str,
                        action="BUY",
                        price=round(exec_price, 4),
                        shares=position,
                        cash_flow=-total_cost,
                        position_after=position,
                        cash_after=round(cash, 2),
                        total_value_after=round(cash + position * close_price, 2),
                        signal_date=signal_date,
                    ))

            elif signal == -1 and position > 0:
                # ---- 卖出 ----
                exec_price = exec_open * (1 - self.slippage)
                revenue = position * exec_price
                commission = revenue * self.commission_rate
                total_revenue = revenue - commission
                cash += total_revenue

                self.trades.append(Trade(
                    date=date_str,
                    action="SELL",
                    price=round(exec_price, 4),
                    shares=position,
                    cash_flow=total_revenue,
                    position_after=0,
                    cash_after=round(cash, 2),
                    total_value_after=round(cash, 2),
                    signal_date=signal_date,
                ))
                position = 0

            # 记录当日组合总价值
            portfolio_values.append(round(cash + position * close_price, 2))

        # 如果最后还持有仓位，按最后收盘价平仓
        if position > 0:
            final_price = float(closes[-1]) * (1 - self.slippage)
            revenue = position * final_price
            commission = revenue * self.commission_rate
            cash += revenue - commission
            self.trades.append(Trade(
                date=str(dates[-1]),
                action="SELL (强制平仓)",
                price=round(final_price, 4),
                shares=position,
                cash_flow=revenue - commission,
                position_after=0,
                cash_after=round(cash, 2),
                total_value_after=round(cash, 2),
                signal_date=None,
            ))
            position = 0
            portfolio_values[-1] = round(cash, 2)

        # ---------- 绩效计算 ----------
        final_value = round(cash, 2)
        total_return_pct = round((final_value - self.initial_capital) / self.initial_capital * 100, 2)

        # 年化收益率
        days = len(df)
        if days > 0:
            annualized_return = round(
                ((final_value / self.initial_capital) ** (252 / days) - 1) * 100, 2
            )
        else:
            annualized_return = 0.0

        # 最大回撤
        peak = np.maximum.accumulate(portfolio_values)
        drawdowns = (np.array(portfolio_values) - peak) / peak
        max_drawdown = float(np.min(drawdowns)) * 100 if len(drawdowns) > 0 else 0.0

        # 夏普比率（简化版，假设无风险利率为 0）
        if len(portfolio_values) >= 2:
            daily_returns = np.diff(portfolio_values) / portfolio_values[:-1]
            mean_daily = np.mean(daily_returns)
            std_daily = np.std(daily_returns)
            sharpe = round((mean_daily / std_daily * np.sqrt(252)), 2) if std_daily > 0 else 0.0
        else:
            sharpe = 0.0

        # 胜率
        winning_trades = 0
        buy_trades = [t for t in self.trades if t.action == "BUY"]
        sell_trades = [t for t in self.trades if t.action.startswith("SELL")]
        for b, s in zip(buy_trades, sell_trades):
            if s.cash_flow > abs(b.cash_flow):
                winning_trades += 1
        total_pairs = min(len(buy_trades), len(sell_trades))
        win_rate = round(winning_trades / total_pairs * 100, 2) if total_pairs > 0 else 0.0

        return BacktestResult(
            ticker=ticker,
            start_date=str(dates[0]),
            end_date=str(dates[-1]),
            initial_capital=self.initial_capital,
            final_value=final_value,
            total_return_pct=total_return_pct,
            annualized_return_pct=annualized_return,
            max_drawdown_pct=round(max_drawdown, 2),
            sharpe_ratio=sharpe,
            win_rate_pct=win_rate,
            total_trades=len(self.trades),
            trades=self.trades,
        )

    def print_report(self, result: BacktestResult) -> None:
        """打印格式化的回测报告"""
        print("\n" + "=" * 60)
        print(f"📊 回测报告 — {result.ticker}")
        print("=" * 60)
        print(f"  回测区间:  {result.start_date} ~ {result.end_date}")
        print(f"  初始资金:  ${result.initial_capital:,.2f}")
        print(f"  最终资金:  ${result.final_value:,.2f}")
        color = "🟢" if result.total_return_pct >= 0 else "🔴"
        print(f"  总收益率:  {color} {result.total_return_pct:+.2f}%")
        print(f"  年化收益:  {result.annualized_return_pct:+.2f}%")
        print(f"  最大回撤:  {result.max_drawdown_pct:.2f}%")
        print(f"  夏普比率:  {result.sharpe_ratio}")
        print(f"  胜率:      {result.win_rate_pct:.1f}%")
        print(f"  交易次数:  {result.total_trades}")
        print(f"  手续费率:  {self.commission_rate:.4f}")
        print("-" * 60)

        if result.trades:
            print(f"  最近 5 笔交易:")
            for t in result.trades[-5:]:
                direction = "买入" if t.action == "BUY" else "卖出"
                print(
                    f"    {t.date}  {direction} {t.shares}股 @${t.price:.2f}  "
                    f"现金流:{t.cash_flow:+.2f}  总价值:{t.total_value_after:,.2f}"
                )
        print("=" * 60)


# ============================================================
# 辅助函数
# ============================================================

def run_simple_backtest(ticker: str, data_json: list) -> BacktestResult:
    """
    对给定数据运行一次简单的均线交叉策略回测。
    这是一个"一键式"快捷函数。

    Args:
        ticker:    股票代码
        data_json: fetch_historical_data 返回的 data 列表

    Returns:
        BacktestResult
    """
    strategy = SimpleMACrossoverStrategy(short_window=5, long_window=20)
    bt = Backtester()
    df = pd.DataFrame(data_json)
    sig_df = strategy.generate_signals(df)
    result = bt.run(ticker, data_json, sig_df)
    bt.print_report(result)
    return result
