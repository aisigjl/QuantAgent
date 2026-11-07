"""
Skills 单元测试
--------------
测试所有 Skill 函数的正确性和鲁棒性。
注意：这些测试需要网络连接（yfinance 数据获取）。
"""
import json
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.network

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from skills.data_fetcher import fetch_historical_data, get_current_price
from skills.indicators import calculate_technical_indicators
from skills.analyzer import analyze_price_action, generate_trading_signal


def test_fetch_historical_data():
    """测试数据获取"""
    print("=" * 60)
    print("TEST 1: fetch_historical_data")
    print("=" * 60)

    # 正常情况
    result = fetch_historical_data("AAPL", "2024-01-01", "2024-06-30", "1d")
    assert result["success"], f"数据获取失败: {result.get('error')}"
    assert len(result["data"]) > 0, "返回数据为空"
    assert result["metadata"]["row_count"] > 0, "行数为 0"
    print(f"  ✅ 获取到 {result['metadata']['row_count']} 根 K 线")
    print(f"  ✅ 日期范围: {result['metadata']['date_start']} ~ {result['metadata']['date_end']}")
    print(f"  ✅ 涨跌幅: {result['metadata']['change_pct']}%")

    # 无效股票代码 - 应返回 success=False
    result_bad = fetch_historical_data("ZZZZZZZZZZZ", "2024-01-01", "2024-01-10", "1d")
    if not result_bad["success"]:
        print(f"  ✅ 无效代码正确处理: {result_bad['error'][:80]}")
    else:
        print(f"  ⚠️ 无效代码未报错（可能 YFinance 返回了空数据）")

    # 无效日期
    result_date = fetch_historical_data("AAPL", "not-a-date", "2024-01-10", "1d")
    assert not result_date["success"], "无效日期应报错"
    print(f"  ✅ 无效日期处理: {result_date['error'][:80]}")

    print()


def test_indicators():
    """测试技术指标计算"""
    print("=" * 60)
    print("TEST 2: calculate_technical_indicators")
    print("=" * 60)

    # 先获取数据
    raw = fetch_historical_data("AAPL", "2024-01-01", "2024-06-30", "1d")
    assert raw["success"], f"前置数据获取失败: {raw.get('error')}"

    result = calculate_technical_indicators("AAPL", raw["data"])
    assert result["success"], f"指标计算失败: {result.get('error')}"
    assert result["indicators"], "指标结果为空"

    # 检查各指标
    inds = result["indicators"]
    assert "ma" in inds, "缺少 MA 指标"
    assert "macd" in inds, "缺少 MACD 指标"
    assert "rsi" in inds, "缺少 RSI 指标"
    assert "bollinger" in inds, "缺少布林带指标"

    print(f"  ✅ MA: {json.dumps({k: v for k, v in inds['ma'].items() if k in ('ma_5', 'ma_20', 'ma_50')})}")
    rsi_data = inds["rsi"]
    print(f"  ✅ RSI: {rsi_data.get('rsi', 'N/A')} ({rsi_data.get('zone', 'N/A')})")
    macd_data = inds["macd"]
    print(f"  ✅ MACD: DIF={macd_data.get('macd_dif','?')}, Signal={macd_data.get('cross_signal','?')}")
    print(f"  ✅ 摘要: {result['summary']}")

    # 测试空数据
    result_empty = calculate_technical_indicators("AAPL", [])
    assert not result_empty["success"], "空数据应返回失败"
    print(f"  ✅ 空数据处理: {result_empty['error']}")

    # 测试数据不足
    result_short = calculate_technical_indicators("AAPL", raw["data"][:10])
    assert not result_short["success"], "数据不足应返回失败"
    print(f"  ✅ 数据不足: {result_short['error']}")

    print()


def test_analyzer():
    """测试价格分析与信号生成"""
    print("=" * 60)
    print("TEST 3: analyze_price_action & generate_trading_signal")
    print("=" * 60)

    raw = fetch_historical_data("AAPL", "2024-01-01", "2024-06-30", "1d")
    assert raw["success"], f"数据获取失败: {raw.get('error')}"

    ind = calculate_technical_indicators("AAPL", raw["data"])
    assert ind["success"], f"指标计算失败: {ind.get('error')}"

    # 价格分析
    pa = analyze_price_action("AAPL", raw["data"])
    assert pa["success"], f"价格分析失败: {pa.get('error')}"
    assert pa["support_resistance"], "缺少支撑阻力分析"
    assert pa["trend_analysis"], "缺少趋势分析"

    sr = pa["support_resistance"]
    print(f"  ✅ 当前价格: ${sr.get('current_price', '?')}")
    print(f"  ✅ 支撑位: {sr.get('support_levels', [])[:3]}")
    print(f"  ✅ 阻力位: {sr.get('resistance_levels', [])[:3]}")

    trend = pa["trend_analysis"]
    print(f"  ✅ 趋势: {trend.get('description', 'N/A')}")

    # 综合信号
    ts = generate_trading_signal("AAPL", {"indicators": ind, "price_action": pa})
    assert ts["success"], f"信号生成失败: {ts.get('error')}"
    print(f"  ✅ 信号: {ts.get('signal', 'N/A')} (置信度: {ts.get('confidence', 0):.0%})")
    print(f"  ✅ 理由: {'; '.join(ts.get('reasons', [])[:3])}")
    if ts.get("warnings"):
        print(f"  ✅ 风险: {'; '.join(ts.get('warnings', [])[:3])}")

    print()


def test_get_current_price():
    """测试实时价格获取"""
    print("=" * 60)
    print("TEST 4: get_current_price")
    print("=" * 60)

    result = get_current_price("AAPL")
    print(f"  {'✅' if result['success'] else '❌'} {result}")
    print()


def main():
    try:
        test_fetch_historical_data()
        test_indicators()
        test_analyzer()
        test_get_current_price()
        print("=" * 60)
        print("🎉 所有测试通过！")
        print("=" * 60)
    except AssertionError as ae:
        print(f"\n❌ 测试失败: {ae}")
        raise
    except Exception as e:
        print(f"\n❌ 测试异常: {type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    main()
