#!/usr/bin/env python3
"""
AI 炒股与历史数据分析 Agent — 项目入口
==========================================
提供三种运行模式：
  1. 交互模式:       python main.py --interactive
  2. 单次分析模式:   python main.py --ticker AAPL --months 3
  3. 多智能体流水线: python main.py --ticker NVDA --multi-agent --event "美联储降息"

使用方法:
  # 交互式对话
  python main.py --interactive

  # 单次分析（通用 Agent）
  python main.py --ticker AAPL --months 3
  python main.py --ticker 600519.SS --months 6
  python main.py --ticker TSLA --start 2024-01-01 --end 2024-06-30

  # 仅回测（不调用 LLM）
  python main.py --ticker AAPL --backtest-only

  # 多智能体流水线 (Chief → News + Tech → 综合决策)
  python main.py --ticker NVDA --multi-agent --event "美联储降息50bp"
  python main.py --ticker 600519.SS --multi-agent
"""

import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Preserve the original interface at the default URL and keep CLI analysis available.
if __name__ == "__main__":
    if "--legacy-web" in sys.argv:
        sys.argv[sys.argv.index("--legacy-web")] = "--web"
    if (len(sys.argv) == 1 or "--web" in sys.argv or "--studio" in sys.argv) and "--share" not in sys.argv:
        from platform_app.__main__ import main as platform_main
        args = [arg for arg in sys.argv[1:] if arg not in ("--web", "--studio")]
        if "--studio" in sys.argv:
            args += ["--ui", "studio"]
        raise SystemExit(platform_main(args))

# 确保项目根目录在 Python Path 中
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

# Keep plotting/font caches writable in sandboxed or locked-down desktops.
CACHE_ROOT = PROJECT_ROOT / "data" / "cache"
os.environ.setdefault("MPLCONFIGDIR", str(CACHE_ROOT / "matplotlib"))
os.environ.setdefault("XDG_CACHE_HOME", str(CACHE_ROOT / "xdg"))
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)
Path(os.environ["XDG_CACHE_HOME"]).mkdir(parents=True, exist_ok=True)

from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown

from config.settings import settings
from agent.core import TradingAgent
from skills.data_fetcher import fetch_historical_data
from skills.indicators import calculate_technical_indicators
from skills.analyzer import analyze_price_action, generate_trading_signal
from engine.backtester import run_simple_backtest

# 美化输出
console = Console()


# ============================================================
# 横幅
# ============================================================

BANNER = r"""
   █████╗ ██╗    ████████╗██████╗  █████╗ ██████╗ ██╗███╗   ██╗ ██████╗
  ██╔══██╗██║    ╚══██╔══╝██╔══██╗██╔══██╗██╔══██╗██║████╗  ██║██╔════╝
  ███████║██║       ██║   ██████╔╝███████║██║  ██║██║██╔██╗ ██║██║  ███╗
  ██╔══██║██║       ██║   ██╔══██╗██╔══██║██║  ██║██║██║╚██╗██║██║   ██║
  ██║  ██║██║       ██║   ██║  ██║██║  ██║██████╔╝██║██║ ╚████║╚██████╔╝
  ╚═╝  ╚═╝╚═╝       ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝╚═════╝ ╚═╝╚═╝  ╚═══╝ ╚═════╝
                        🤖 AI-Powered Trading Agent
"""


# ============================================================
# 核心功能
# ============================================================

def run_analysis(
    ticker: str,
    start_date: str,
    end_date: str = "",
    interval: str = "1d",
    verbose: bool = True,
) -> str:
    """
    执行完整的股票分析流程（不经过 LLM 决策，直接按流程调用 Skills）。

    Args:
        ticker:     股票代码
        start_date: 起始日期
        end_date:   结束日期
        interval:   K 线周期
        verbose:    是否打印详细日志

    Returns:
        分析结果文本
    """
    if not end_date:
        end_date = datetime.now().strftime("%Y-%m-%d")

    console.print(f"\n[bold cyan]📈 开始分析 {ticker} ({start_date} ~ {end_date})[/bold cyan]\n")

    # ---- Step 1: 获取数据 ----
    console.print("[yellow]⏳ Step 1/4: 获取历史行情数据...[/yellow]")
    raw = fetch_historical_data(ticker, start_date, end_date, interval)
    if not raw["success"]:
        return f"❌ 数据获取失败: {raw.get('error', 'Unknown')}"
    console.print(f"  ✅ 获取到 {raw['metadata']['row_count']} 根 K 线")

    # ---- Step 2: 技术指标 ----
    console.print("[yellow]⏳ Step 2/4: 计算技术指标...[/yellow]")
    ind = calculate_technical_indicators(ticker, raw["data"])
    if not ind["success"]:
        return f"❌ 指标计算失败: {ind.get('error', 'Unknown')}"
    console.print(f"  ✅ {ind['summary']}")

    # ---- Step 3: 价格分析 ----
    console.print("[yellow]⏳ Step 3/4: 分析价格行为...[/yellow]")
    pa = analyze_price_action(ticker, raw["data"])
    if not pa["success"]:
        return f"❌ 价格分析失败: {pa.get('error', 'Unknown')}"
    console.print(f"  ✅ {pa['summary']}")

    # ---- Step 4: 交易信号 ----
    console.print("[yellow]⏳ Step 4/4: 生成交易信号...[/yellow]")
    ts = generate_trading_signal(
        ticker,
        {"indicators": ind, "price_action": pa},
    )
    if not ts["success"]:
        return f"❌ 信号生成失败: {ts.get('error', 'Unknown')}"

    signal_emoji = {"BUY": "🟢", "SELL": "🔴", "HOLD": "🟡"}
    emoji = signal_emoji.get(ts["signal"], "⚪")
    console.print(f"  ✅ 信号: {emoji} {ts['signal']} (置信度: {ts['confidence']:.0%})")

    # ---- 格式化输出 ----
    report = format_report(ticker, raw, ind, pa, ts)
    console.print(Panel(Markdown(report), title=f"📊 {ticker} 分析报告", border_style="cyan"))
    return report


def format_report(
    ticker: str,
    raw: dict,
    ind: dict,
    pa: dict,
    ts: dict,
) -> str:
    """将分析结果格式化为 Markdown 报告"""
    meta = raw.get("metadata", {})
    lines = [
        f"# 📊 {ticker} 量化分析报告",
        f"",
        f"**分析日期**: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"**数据区间**: {meta.get('date_start', 'N/A')} ~ {meta.get('date_end', 'N/A')}",
        f"**数据量**: {meta.get('row_count', 0)} 根 K 线",
        f"**区间涨跌幅**: {meta.get('change_pct', 'N/A')}%",
        f"",
        f"---",
        f"",
        f"## 📈 技术指标",
        f"",
    ]

    # RSI
    rsi = ind.get("indicators", {}).get("rsi", {})
    if rsi:
        lines.append(f"- **RSI(14)**: {rsi.get('rsi', 'N/A')} → {rsi.get('zone', '')}")
    # MACD
    macd = ind.get("indicators", {}).get("macd", {})
    if macd:
        cross = macd.get("cross_signal", "none")
        cross_label = {"golden_cross": "🟢 金叉", "death_cross": "🔴 死叉", "none": "无"}.get(cross, str(cross))
        lines.append(f"- **MACD**: DIF={macd.get('macd_dif','N/A')} DEA={macd.get('macd_dea','N/A')} → {cross_label}")

    # 布林带
    bb = ind.get("indicators", {}).get("bollinger", {})
    if bb:
        lines.append(f"- **布林带**: 位置={bb.get('position','')} ({bb.get('position_pct','')}%)")

    # 成交量
    vol = ind.get("indicators", {}).get("volume_ma", {})
    if vol:
        lines.append(f"- **成交量**: {vol.get('description','')} (当前/均量 = {vol.get('vol_ratio','')}x)")

    lines += [
        f"",
        f"## 📉 价格行为分析",
        f"",
    ]

    trend = pa.get("trend_analysis", {})
    if trend:
        lines.append(f"- **趋势**: {trend.get('description','')}")
        lines.append(f"- **MA20**: {trend.get('ma20','N/A')} | **MA50**: {trend.get('ma50','N/A')}")

    sr = pa.get("support_resistance", {})
    if sr:
        lines.append(f"- **当前价格**: ${sr.get('current_price','N/A')}")
        if sr.get("nearest_support"):
            lines.append(f"- **最近支撑位**: ${sr['nearest_support']} (距离 {sr.get('dist_to_support_pct','')}%)")
        if sr.get("nearest_resistance"):
            lines.append(f"- **最近阻力位**: ${sr['nearest_resistance']} (距离 {sr.get('dist_to_resistance_pct','')}%)")

    patterns = pa.get("pattern_analysis", {}).get("recent_patterns", [])
    if patterns:
        lines.append(f"- **近期形态**: {', '.join(patterns)}")

    lines += [
        f"",
        f"---",
        f"",
        f"## 🎯 交易信号",
        f"",
    ]

    signal_emoji = {"BUY": "🟢", "SELL": "🔴", "HOLD": "🟡"}.get(ts.get("signal", ""), "⚪")
    lines.append(f"**信号**: {signal_emoji} **{ts.get('signal', 'N/A')}**")
    lines.append(f"**置信度**: {ts.get('confidence', 0):.0%}")

    reasons = ts.get("reasons", [])
    if reasons:
        lines.append(f"")
        lines.append(f"### ✅ 决策理由")
        for r in reasons:
            lines.append(f"- {r}")

    warnings = ts.get("warnings", [])
    if warnings:
        lines.append(f"")
        lines.append(f"### ⚠️ 风险提示")
        for w in warnings:
            lines.append(f"- {w}")

    lines += [
        f"",
        f"---",
        f"",
        f"*⚠️ 以上分析仅供参考，不构成投资建议。投资有风险，入市需谨慎。*",
    ]
    return "\n".join(lines)


# ============================================================
# 交互模式
# ============================================================

def run_interactive():
    """交互式对话模式：通过 LLM Agent 进行多轮对话"""
    console.print(BANNER, style="bold cyan")
    console.print(f"[dim]LLM: {settings.LLM_BASE_URL} | Model: {settings.LLM_MODEL}[/dim]")
    console.print("[dim]输入 'exit' 或 'quit' 退出，输入 'help' 查看帮助[/dim]\n")

    try:
        agent = TradingAgent()
    except Exception as e:
        console.print(f"[red]❌ Agent 初始化失败: {e}[/red]")
        console.print("[yellow]切换到本地规则模式（不需要 LLM）...[/yellow]")
        run_local_mode()
        return

    while True:
        try:
            user_input = console.input("[bold green]🧑 你: [/bold green]").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n👋 再见！")
            break

        if not user_input:
            continue

        if user_input.lower() in ("exit", "quit", "q"):
            console.print("👋 再见！")
            break

        if user_input.lower() in ("help", "h", "?"):
            print_help()
            continue

        if user_input.lower() in ("stats", "s"):
            console.print(
                f"[dim]📊 统计: {agent.stats['total_steps']} 推理步, "
                f"{agent.stats['tool_calls']} 工具调用, "
                f"{agent.stats['total_tokens']} tokens[/dim]"
            )
            continue

        # 调用 Agent
        console.print("[dim]🤖 Agent 思考中...[/dim]")
        response = agent.chat(user_input)
        console.print(f"\n[bold blue]🤖 Agent:[/bold blue]")
        console.print(Markdown(response))


def run_local_mode():
    """本地规则模式：不依赖 LLM，通过命令行交互触发分析"""
    console.print("[yellow]📋 本地规则模式 — 输入股票代码和日期范围进行分析[/yellow]")
    console.print("[dim]格式: <TICKER> <N个月>  例如: AAPL 3  或  TSLA 6[/dim]\n")

    while True:
        try:
            user_input = console.input("[bold green]📊 输入: [/bold green]").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n👋 再见！")
            break

        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", "q"):
            break

        parts = user_input.split()
        if len(parts) >= 2:
            ticker = parts[0].upper()
            try:
                months = int(parts[1])
            except ValueError:
                months = 3
        elif len(parts) == 1:
            ticker = parts[0].upper()
            months = 3
        else:
            console.print("[red]格式错误。使用: TICKER MONTHS (如 AAPL 3)[/red]")
            continue

        start = (datetime.now() - timedelta(days=months * 30)).strftime("%Y-%m-%d")
        end = datetime.now().strftime("%Y-%m-%d")
        run_analysis(ticker, start, end)


def print_help():
    """打印帮助信息"""
    help_text = """
## 🆘 可用命令

| 命令 | 说明 |
|------|------|
| `<任意问题>` | 向 AI Agent 提问（如"分析 AAPL 过去3个月走势"） |
| `stats` / `s` | 查看 Agent 运行统计 |
| `help` / `h` | 显示此帮助 |
| `exit` / `quit` | 退出程序 |

## 💡 示例问题

- 分析 AAPL 过去三个月的走势并给出交易建议
- 计算 TSLA 最近半年的 MACD 和 RSI 指标
- GOOGL 现在值得买入吗？帮我全面分析一下
- 对比 MSFT 和 AAPL 近期的技术面表现
"""
    console.print(Markdown(help_text))


# ============================================================
# CLI 参数解析
# ============================================================

def parse_args():
    parser = argparse.ArgumentParser(
        description="AI 炒股与历史数据分析 Agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python main.py                                    # 交互模式
  python main.py --ticker AAPL --months 3           # 分析 AAPL 近3个月
  python main.py --ticker TSLA --start 2024-01-01 --end 2024-06-30
  python main.py --ticker AAPL --backtest-only       # 仅回测（不调用 LLM）
        """,
    )
    parser.add_argument("--interactive", action="store_true", help="使用原终端交互模式")
    parser.add_argument("--ticker", "-t", type=str, help="股票代码")
    parser.add_argument("--months", "-m", type=int, default=3, help="回溯月数（默认 3）")
    parser.add_argument("--start", type=str, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=str, help="结束日期 YYYY-MM-DD")
    parser.add_argument("--interval", type=str, default="1d", help="K线周期（默认 1d）")
    parser.add_argument("--backtest-only", action="store_true", help="仅运行回测，不调用 LLM")
    parser.add_argument("--multi-agent", action="store_true", help="启用多智能体流水线 (ChiefStrategist)")
    parser.add_argument("--event", type=str, help="多智能体模式下的事件描述（如 '美联储降息50bp'）")
    parser.add_argument("--verbose", "-v", action="store_true", default=True, help="详细输出")
    parser.add_argument("--web", action="store_true", help="启动 Gradio Web 可视化界面")
    parser.add_argument("--port", type=int, default=7860, help="Web 服务端口（默认 7860）")
    parser.add_argument("--share", action="store_true", help="生成 Gradio 公网分享链接")
    return parser.parse_args()


# ============================================================
# Main
# ============================================================

def main():
    args = parse_args()

    # Web 可视化模式
    if args.web:
        console.print("[cyan]🌐 启动 Gradio Web 界面...[/cyan]")
        from web.app import launch
        launch(port=args.port, share=args.share)
        return

    # ---- 多智能体流水线模式 ----
    if args.multi_agent and args.ticker:
        console.print(f"[cyan]🚀 启动多智能体分析流水线[/cyan]")
        console.print(f"   标的: {args.ticker.upper()}")
        if args.event:
            console.print(f"   事件: {args.event}")

        from agent.skill_registry import SkillRegistry
        from agent.chief_strategist import ChiefStrategist

        registry = SkillRegistry()
        chief = ChiefStrategist(registry)
        report = chief.analyze(
            ticker=args.ticker.upper(),
            event=args.event,
        )
        console.print(report)
        return

    # 如果没有指定 ticker，进入交互模式
    if not args.ticker:
        run_interactive()
        return

    # 计算日期范围
    if args.start:
        start_date = args.start
    else:
        start_date = (datetime.now() - timedelta(days=args.months * 30)).strftime("%Y-%m-%d")

    end_date = args.end or datetime.now().strftime("%Y-%m-%d")

    ticker = args.ticker.upper()

    # 仅回测模式
    if args.backtest_only:
        console.print(f"[cyan]🔬 回测模式: {ticker} ({start_date} ~ {end_date})[/cyan]")
        raw = fetch_historical_data(ticker, start_date, end_date, args.interval)
        if not raw["success"]:
            console.print(f"[red]❌ {raw['error']}[/red]")
            return
        run_simple_backtest(ticker, raw["data"])
        return

    # 分析模式
    run_analysis(ticker, start_date, end_date, args.interval, args.verbose)


if __name__ == "__main__":
    main()
