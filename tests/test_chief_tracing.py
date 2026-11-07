from agent.chief_strategist import ChiefStrategist
from agent.observability import load_trace_events


class _Registry:
    def get_tools_by_names(self, _names):
        return []


def test_chief_exports_time_ordered_team_trace(tmp_path):
    chief = ChiefStrategist(_Registry())
    chief.news_analyst.trace.emit(agent="NewsAnalyst", event_type="start", step=0)
    chief.tech_analyst.trace.emit(agent="TechAnalyst", event_type="start", step=0)
    chief.risk_manager.trace.emit(agent="RiskManager", event_type="start", step=0)
    chief.trace.emit(agent="ChiefStrategist", event_type="final", step=1, success=True)

    path = chief.export_team_trace(str(tmp_path / "team.jsonl"))
    events = load_trace_events(path)

    assert {event.agent for event in events} == {
        "NewsAnalyst", "TechAnalyst", "RiskManager", "ChiefStrategist"
    }
    assert len(events) == 4
