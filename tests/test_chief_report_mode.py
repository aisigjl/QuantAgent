from agent.chief_strategist import ChiefStrategist, NEWS_REPORT_PROMPT


class StubAgent:
    def __init__(self, result: str):
        self.result = result
        self._on_step = None

    def run(self, _query: str) -> str:
        return self.result


def _public_report() -> str:
    return "\n\n".join(
        [
            "### 1. 核心结论\n方向待确认，判断把握中等。",
            "### 2. 可能影响\n短期波动可能放大。",
            "### 3. 判断依据\n新闻、书籍和历史表现。",
            "### 4. 接下来关注\n观察成交量。",
            "### 5. 应对参考\n持仓者与未持仓者均等待确认。",
            "### 6. 风险提醒\n趋势背离时判断失效，不构成投资建议。",
        ]
    )


def test_report_mode_yields_only_final_public_report_and_structured_progress():
    chief = object.__new__(ChiefStrategist)
    chief.news_analyst = StubAgent("RAW_NEWS_REPORT")
    chief.tech_analyst = StubAgent("RAW_TECH_REPORT")
    chief.risk_manager = StubAgent("RAW_RISK_REPORT")
    prompts = []
    def run(query, *, system_prompt):
        prompts.append(system_prompt)
        return _public_report()
    chief.run = run
    progress = []

    chunks = list(
        chief.process_event_stream(
            ticker="^GSPC",
            event="美联储降息",
            evidence_context="已验证证据",
            output_mode="report",
            progress_callback=lambda stage, message: progress.append((stage, message)),
        )
    )
    final = chunks[-1]

    assert final == _public_report()
    assert prompts == [NEWS_REPORT_PROMPT]
    assert "RAW_NEWS_REPORT" not in final
    assert "NewsAnalyst" not in final
    assert [stage for stage, _ in progress] == ["补充背景", "评估市场影响", "检查风险", "形成结论"]
