from pathlib import Path

from web.pages.home import _final_report


def _quick_report() -> str:
    return _final_report(
        {
            "title": "半导体板块盘中走强",
            "source": "财联社",
            "impact": "HIGH",
        },
        ["半导体"],
        True,
        [
            {
                "book": "金融市场技术分析",
                "page": 382,
                "excerpt": "板块联动需要价格趋势和成交量共同确认。",
            }
        ],
        True,
        True,
        True,
    )


def test_quick_report_uses_six_user_sections_without_internal_terms():
    report = _quick_report()
    for index, section in enumerate(
        ("核心结论", "可能影响", "判断依据", "接下来关注", "应对参考", "风险提醒"),
        1,
    ):
        assert f"### {index}. {section}" in report
    assert "已有持仓" in report
    assert "尚未持仓" in report
    for forbidden in (
        "RAG",
        "Event Trigger",
        "Agent",
        "秒级判断",
        "演示提示",
        "可审计过程",
        "最终交易指令",
    ):
        assert forbidden not in report


def test_home_no_longer_contains_latest_auto_report_button():
    source = (Path(__file__).resolve().parents[1] / "web" / "pages" / "home.py").read_text(
        encoding="utf-8"
    )
    assert "查看最新自动报告" not in source
    assert "show_auto_btn" not in source
    assert "一键检查新快讯" in source
    assert "poll_now_btn" not in source
