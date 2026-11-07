import json
from pathlib import Path

from agent.chief_strategist import ChiefStrategist, REPORT_PREVIEW_CHARS
from agent.report_artifacts import ReportArtifactWorkspace, read_report_artifact
from agent.skill_registry import SkillRegistry


def test_report_artifact_is_chunked_scoped_and_removed_after_pipeline():
    report = "A" * REPORT_PREVIEW_CHARS + "TAIL_MARKER"

    with ReportArtifactWorkspace() as workspace:
        artifact = workspace.write_report("technical", report)
        assert artifact.path.is_file()

        context = ChiefStrategist._report_context_for_risk(
            "技术面报告", report, artifact
        )
        assert "A" * REPORT_PREVIEW_CHARS in context
        assert "TAIL_MARKER" not in context
        assert artifact.artifact_id in context
        assert f"offset={REPORT_PREVIEW_CHARS}" in context

        chunk = read_report_artifact(artifact.artifact_id, offset=REPORT_PREVIEW_CHARS)
        assert chunk["success"] is True
        assert chunk["content"] == "TAIL_MARKER"
        assert "path" not in chunk

        unknown = read_report_artifact("not-a-valid-artifact")
        assert unknown["success"] is False

    assert not artifact.path.exists()
    assert read_report_artifact(artifact.artifact_id)["success"] is False


def test_internal_report_reader_is_hidden_from_generic_agent_but_whitelistable():
    schema_path = Path(__file__).resolve().parents[1] / "skills" / "read_analysis_artifact.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["internal"] is True

    registry = object.__new__(SkillRegistry)
    registry._schemas = [{"type": schema["type"], "function": schema["function"]}]
    registry._internal_tool_names = {"read_analysis_artifact"}

    assert registry.get_openai_tools() == []
    assert registry.get_tools_by_names(["read_analysis_artifact"])[0]["function"]["name"] == (
        "read_analysis_artifact"
    )


def test_cli_runs_same_four_agent_phases_as_web():
    calls = []

    class Worker:
        def __init__(self, name, report):
            self.name = name
            self.report = report

        def run(self, query):
            calls.append((self.name, query))
            return self.report

    chief = object.__new__(ChiefStrategist)
    chief.news_analyst = Worker("News", "NEWS_REPORT")
    chief.tech_analyst = Worker("Tech", "TECH_REPORT")
    chief.risk_manager = Worker("Risk", "RISK_REPORT")

    def synthesize(query):
        calls.append(("Chief", query))
        return "FINAL_REPORT"

    chief.run = synthesize
    assert chief.analyze("000066", event="测试事件") == "FINAL_REPORT"
    assert [name for name, _ in calls] == ["News", "Tech", "Risk", "Chief"]
    assert "000066.SZ" in calls[2][1]
    assert "NEWS_REPORT" in calls[2][1]
    assert "TECH_REPORT" in calls[2][1]
    assert "RISK_REPORT" in calls[3][1]
