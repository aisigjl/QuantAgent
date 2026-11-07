from web.components.chat_trace import render_trace


def test_idle_and_active_trace():
    assert "等待提问" in render_trace([])
    events = [{"type": "session_start"}, {"type": "step_summary", "step": 1},
              {"type": "tool_call", "step": 1, "tool_name": "fetch_historical_data"}]
    html = render_trace(events)
    assert 'chat-trace-view active' in html
    assert "获取行情数据" in html and "进行中" in html
    assert "资料查询 0 / 1" in html
    assert html.count('trace-item active') == 1


def test_result_updates_same_node_without_duplicate_tools():
    events = [{"type": "tool_call", "step": 1, "tool_name": "fetch_historical_data"},
              {"type": "tool_result", "step": 1, "tool_name": "fetch_historical_data", "success": True},
              {"type": "final", "content": "回复"}]
    html = render_trace(events)
    assert "回复已生成" in html and "资料查询 1 / 1" in html
    assert html.count('trace-item done') == 1
    assert "进行中" not in html


def test_failures_and_missing_results_not_marked_success():
    events = [{"type": "tool_call", "step": 1, "tool_name": "fetch_historical_data"},
              {"type": "tool_result", "step": 1, "tool_name": "fetch_historical_data", "success": False},
              {"type": "tool_call", "step": 2, "tool_name": "search_financial_web"},
              {"type": "final", "content": "回复"}]
    html = render_trace(events)
    assert "部分查询或处理未完成" in html
    assert "未收到结果" in html and "资料查询 0 / 2" in html
    assert 'trace-item done' not in html


def test_private_event_content_is_not_exposed():
    html = render_trace([{"type": "thinking", "content": "private-thought"},
                         {"type": "tool_result", "tool_name": "<script>alert(1)</script>", "summary": "private-result"},
                         {"type": "error", "message": "private-key"}, {"type": "interrupted"}])
    assert "private" not in html and "<script>" not in html
    assert "回复未完成" in html


def test_empty_final_and_interruption_stop_active_state():
    for ending in [{"type": "final", "content": " "}, {"type": "interrupted"}]:
        html = render_trace([{"type": "step_summary", "step": 1}, ending])
        assert 'chat-trace-view warning' in html
        assert 'trace-item active' not in html
        assert 'trace-item done' not in html
