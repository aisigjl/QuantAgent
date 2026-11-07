from event_trigger.service import deterministic_evidence_report, ensure_user_report


def _bundle():
    analogs = [
        {
            "decision_date": "2025-12-10",
            "basis_points": -25,
            "d1_return_pct": 0.8843,
            "d3_return_pct": -0.3509,
            "d5_return_pct": -1.7408,
            "max_rise_pct": 0.8843,
            "max_drawdown_pct": -1.7408,
            "source_url": "https://www.federalreserve.gov/example",
        }
    ]
    summary = {
        "sample_size": 1,
        "average_d1_return_pct": 0.8843,
        "average_d3_return_pct": -0.3509,
        "average_d5_return_pct": -1.7408,
        "average_max_rise_pct": 0.8843,
        "average_max_drawdown_pct": -1.7408,
        "d5_positive_ratio": 0,
        "d5_dominant_direction": "down",
    }
    historical = {
        "analog_status": "complete",
        "analogs": analogs,
        "summary": summary,
        "data_source": "Yahoo Finance Chart API",
    }
    return {
        "event": {
            "title": "突发：美联储宣布降息25个基点",
            "source": "测试事件",
            "url": "#",
            "category": "fed_rate_cut",
            "severity": "HIGH",
        },
        "theory_evidence": [
            {
                "book": "金融市场技术分析",
                "page": 379,
                "excerpt": "利率下降通常被认为对股票市场有利。",
                "fused_score": 0.032787,
            }
        ],
        "historical_analogs": analogs,
        "historical_summary": summary,
        "historical_payload": historical,
        "data_quality": {
            "theory_available": True,
            "history_status": "complete",
            "history_source": "Yahoo Finance Chart API",
        },
        "warnings": [],
    }


def test_report_uses_investor_friendly_language_without_internal_json():
    report = deterministic_evidence_report(_bundle())

    for section in (
        "### 1. 核心结论",
        "### 2. 可能影响",
        "### 3. 判断依据",
        "### 4. 接下来关注",
        "### 5. 应对参考",
        "### 6. 风险提醒",
    ):
        assert section in report
    assert "基础事件摘要" in report
    assert "不对涨跌方向给出置信评级" in report
    assert "历史表现概览" in report
    assert "样本表现不能替代对本次事件的判断" in report
    assert "<details><summary>补充阅读资料</summary>" in report
    assert "已有持仓" in report
    assert "尚未持仓" in report
    assert "sample_size" not in report
    assert "theory_available" not in report
    assert "融合分数" not in report
    assert "fed_rate_cut" not in report


def test_optional_note_is_kept_inside_risk_section_without_debug_labels():
    report = deterministic_evidence_report(
        _bundle(),
        "部分补充资料暂不可用，结论需要等待行情确认。",
    )

    assert "部分补充资料暂不可用" in report
    assert "AI 解读说明" not in report
    assert "LLM_API_KEY" not in report
    assert "Agent 状态" not in report


def test_model_output_with_internal_terms_falls_back_to_verified_report():
    fallback = deterministic_evidence_report(_bundle())
    unsafe = fallback + "\n\nNewsAnalyst 原始输出"

    assert ensure_user_report(unsafe, fallback) == fallback
    assert ensure_user_report("只有一段结论", fallback) == fallback
