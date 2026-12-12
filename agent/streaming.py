"""
流式 TradingAgent (Streaming Agent)
-----------------------------------
继承 TradingAgent，提供 generator 模式的 chat_stream() 方法。
每个 ReAct 推理步骤 yield 事件字典，供 Web UI 实时消费。

事件类型:
  - session_start: Agent 启动
  - thinking:      LLM 推理完成
  - tool_call:     即将调用工具
  - tool_result:   工具执行结果
  - mode_switch:   模式切换 (native <-> text)
  - step_summary:  步骤摘要
  - final:         最终回复
  - error:         错误

使用方式:
  agent = StreamingTradingAgent()
  for event in agent.chat_stream("分析 AAPL"):
      print(event)  # 在 Web UI 中逐个渲染
"""

import json
from datetime import datetime
from typing import Generator

import openai

from agent.core import (
    TradingAgent,
    _compact_result_for_llm,
    _is_native_tooling_error,
    _safe_json_loads,
    sanitize_model_content,
)

# The gateway can split a tool tag across multiple deltas. Markdown punctuation
# (including citations, code fences and JSON examples) is ordinary answer text.
_TOOL_PREFIXES = ("<tool_call>", "<|tool", "<｜tool")


def _answer_deltas(stream):
    pending = ""
    in_tool = False
    for event in stream:
        if in_tool or event.type != "content.delta" or not event.delta:
            continue
        text = pending + event.delta
        pending = ""
        if "<" in text:
            lower = text.lower()
            start = min((i for tag in _TOOL_PREFIXES if (i := lower.find(tag)) >= 0), default=-1)
            if start >= 0:
                # Drain the stream for the existing tool parser, without publishing arguments.
                text = text[:start]
                in_tool = True
            else:
                suffix = text[text.rindex("<"):]
                if any(tag.startswith(suffix.lower()) for tag in _TOOL_PREFIXES):
                    pending = suffix
                    text = text[:-len(suffix)]
        if text:
            yield {"type": "assistant_delta", "content": text}
    if pending:
        yield {"type": "assistant_delta", "content": pending}


class StreamingTradingAgent(TradingAgent):
    """
    流式量化交易 Agent。
    继承 TradingAgent 的全部能力（工具注册、记忆管理、双模式切换），
    新增 chat_stream() 生成器方法用于 Web 实时展示 ReAct 过程。
    """

    def chat_stream(self, user_message: str) -> Generator[dict, None, str]:
        """
        流式处理用户消息。每一步推理 yield 一个事件字典，
        最终返回 Agent 的完整回复文本。

        Args:
            user_message: 用户输入的自然语言指令

        Yields:
            dict: 事件对象，包含 type 字段和对应的上下文数据

        Returns:
            str: Agent 最终回复文本（通过 StopIteration.value）
        """
        step_count = 0
        self._current_task_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        self.memory.add_message("user", user_message)

        # ---- session_start 事件 ----
        yield {
            "type": "session_start",
            "model": self.model,
            "mode": self._mode or "auto",
            "max_steps": self.max_steps,
            "stats": dict(self.stats),
        }

        while step_count < self.max_steps:
            step_count += 1

            # ---- step_summary 事件 ----
            yield {
                "type": "step_summary",
                "step": step_count,
                "mode": self._mode or "native",
            }

            try:
                if self._mode == "text":
                    result = yield from self._step_text_mode_stream(step_count)
                else:
                    result = yield from self._step_native_mode_stream(step_count)

                if result is not None:
                    # Agent 完成
                    yield {
                        "type": "final",
                        "step": step_count,
                        "content": result,
                        "stats": dict(self.stats),
                    }
                    return result

            except openai.APIError as e:
                error_msg = f"LLM API 调用失败: {e}"
                yield {
                    "type": "error",
                    "step": step_count,
                    "message": error_msg,
                }
                if step_count == 1:
                    fallback = f"抱歉，连接 LLM 服务失败：{error_msg}\n请检查 API Key 和 Base URL 配置。"
                    yield {"type": "final", "step": step_count, "content": fallback, "stats": dict(self.stats)}
                    return fallback
                # step_count > 1: 持久性错误，尝试模式切换或返回摘要
                if self._mode == "native" and _is_native_tooling_error(e):
                    yield {
                        "type": "mode_switch",
                        "step": step_count,
                        "from": "native",
                        "to": "text",
                        "reason": "检测到原生工具调用不兼容，自动切换模式",
                    }
                    self._mode = "text"
                    self._cleanup_tool_messages_for_text_mode()
                    continue
                summary = yield from self._summary_stream()
                yield {"type": "final", "step": step_count, "content": summary, "stats": dict(self.stats)}
                return summary

            except Exception as e:
                error_msg = f"Agent 执行异常: {type(e).__name__}: {e}"
                yield {
                    "type": "error",
                    "step": step_count,
                    "message": error_msg,
                }
                yield {"type": "final", "step": step_count, "content": f"分析过程中出现异常：{error_msg}", "stats": dict(self.stats)}
                return f"分析过程中出现异常：{error_msg}"

        # 达到最大步数 — 强制生成摘要
        yield {
            "type": "step_summary",
            "step": step_count,
            "mode": "force_summary",
            "message": f"达到最大步数限制 ({self.max_steps})",
        }
        summary = yield from self._summary_stream()
        yield {
            "type": "final",
            "step": step_count,
            "content": summary,
            "stats": dict(self.stats),
        }
        return summary

    def _stream_completion(self, messages, **options):
        with self.client.chat.completions.stream(
            model=self.model, messages=messages, temperature=self.temperature, **options,
        ) as stream:
            yield from _answer_deltas(stream)
            return stream.get_final_completion()

    def _summary_stream(self):
        if not getattr(self, "stream_answer", False):
            return self._force_summary()
        try:
            response = yield from self._stream_completion(self._summary_messages(), max_tokens=2000)
            text = sanitize_model_content(response.choices[0].message.content or "")
            self.memory.add_message("assistant", text)
            return text
        except Exception:
            return self._build_fallback_summary()

    # ================================================================
    # 原生模式流式方法
    # ================================================================

    def _step_native_mode_stream(self, step_count: int) -> Generator[dict, None, str | None]:
        """流式版 _step_native_mode：带事件 yield"""
        messages = self._build_messages_native()

        try:
            if getattr(self, "stream_answer", False):
                response = yield from self._stream_completion(
                    messages, tools=self.registry.get_openai_tools(), tool_choice="auto", max_tokens=4096,
                )
            else:
                response = self._call_llm_native(messages)
        except openai.LengthFinishReasonError:
            # The streaming SDK raises before a truncated tool call can be parsed.
            # Never execute a partial argument buffer.
            self.memory.add_message("user", "上次输出超出长度限制。请基于已有证据简短总结，不再调用工具。")
            yield {"type": "step_summary", "mode": "force_summary", "step": step_count}
            return (yield from self._summary_stream())
        except openai.BadRequestError as e:
            if _is_native_tooling_error(e):
                yield {
                    "type": "mode_switch",
                    "step": step_count,
                    "from": "native",
                    "to": "text",
                    "reason": "LLM 代理不支持原生 Function Calling",
                }
                self._mode = "text"
                self._cleanup_tool_messages_for_text_mode()
                return None
            raise

        choice = response.choices[0]
        finish_reason = choice.finish_reason
        assistant_msg = choice.message

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens

        # 首次成功，锁定 native 模式
        if self._mode is None:
            self._mode = "native"

        # ---- thinking 事件 ----
        yield {
            "type": "thinking",
            "step": step_count,
            "content": assistant_msg.content or "",
            "finish_reason": finish_reason,
            "mode": "native",
        }

        # ---- 判断终止条件 ----
        if finish_reason == "stop":
            content = assistant_msg.content or ""
            leaked_tool_calls = self._parse_tool_calls_from_text(content)
            if leaked_tool_calls:
                yield {
                    "type": "thinking",
                    "step": step_count,
                    "content": "(检测到工具调用，正在执行...)",
                    "finish_reason": "tool_calls",
                    "mode": "text",
                }
                self._mode = "text"
                result_parts = []
                for tc in leaked_tool_calls:
                    tool_name = tc["name"]
                    tool_args = tc["arguments"]

                    yield {
                        "type": "tool_call",
                        "step": step_count,
                        "tool_name": tool_name,
                        "tool_args": tool_args,
                    }

                    result = self._execute_and_record_tool(tool_name, tool_args)

                    yield {
                        "type": "tool_result",
                        "step": step_count,
                        "tool_name": tool_name,
                        "success": result.get("success", False),
                        "summary": self._summarize_tool_result(tool_name, result),
                        "error": result.get("error"),
                    }

                    result_str = json.dumps(_compact_result_for_llm(tool_name, result), ensure_ascii=False, default=str)
                    if len(result_str) > 3000:
                        result_str = result_str[:3000] + "...[truncated]"
                    result_parts.append(
                        f'<tool_result name="{tool_name}">\n{result_str}\n</tool_result>'
                    )

                feedback = "以下是工具执行结果：\n\n" + "\n\n".join(result_parts)
                self.memory.add_message("user", feedback)
                return None

            final_text = sanitize_model_content(content)
            self.memory.add_message("assistant", final_text)
            return final_text

        elif finish_reason == "tool_calls":
            tool_calls = assistant_msg.tool_calls
            self.memory.add_message(
                "assistant",
                assistant_msg.content or "",
                tool_calls=self._serialize_tool_calls(tool_calls),
            )

            for tc in tool_calls:
                tool_name = tc.function.name
                tool_args = _safe_json_loads(tc.function.arguments, tool_name)

                # ---- tool_call 事件 ----
                yield {
                    "type": "tool_call",
                    "step": step_count,
                    "tool_name": tool_name,
                    "tool_args": tool_args,
                }

                result = self._execute_and_record_tool(tool_name, tool_args, tool_call_id=tc.id)

                # ---- tool_result 事件 ----
                yield {
                    "type": "tool_result",
                    "step": step_count,
                    "tool_name": tool_name,
                    "success": result.get("success", False),
                    "summary": self._summarize_tool_result(tool_name, result),
                    "error": result.get("error"),
                }

            return None

        elif finish_reason == "length":
            self.memory.compact()
            return None

        else:
            final_text = sanitize_model_content(assistant_msg.content or "")
            self.memory.add_message("assistant", final_text or f"[finish_reason={finish_reason}]")
            return final_text

    # ================================================================
    # 文本模式流式方法
    # ================================================================

    def _step_text_mode_stream(self, step_count: int) -> Generator[dict, None, str | None]:
        """流式版 _step_text_mode：带事件 yield"""
        messages = self._build_messages_text()

        if getattr(self, "stream_answer", False):
            try:
                response = yield from self._stream_completion(messages, max_tokens=2000)
            except openai.LengthFinishReasonError:
                yield {"type": "step_summary", "mode": "force_summary", "step": step_count}
                return (yield from self._summary_stream())
        else:
            response = self._call_llm_text(messages)

        choice = response.choices[0]
        assistant_msg = choice.message
        content = assistant_msg.content or ""

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens

        # 解析工具调用
        tool_calls_parsed = self._parse_tool_calls_from_text(content)

        # ---- thinking 事件 ----
        text_only = sanitize_model_content(content)
        yield {
            "type": "thinking",
            "step": step_count,
            "content": text_only or "(调用工具中...)",
            "finish_reason": "tool_calls" if tool_calls_parsed else "stop",
            "mode": "text",
        }

        if tool_calls_parsed:
            self.memory.add_message("assistant", content)

            result_parts = []
            for tc in tool_calls_parsed:
                tool_name = tc["name"]
                tool_args = tc["arguments"]

                # ---- tool_call 事件 ----
                yield {
                    "type": "tool_call",
                    "step": step_count,
                    "tool_name": tool_name,
                    "tool_args": tool_args,
                }

                result = self._execute_and_record_tool(tool_name, tool_args)

                # ---- tool_result 事件 ----
                yield {
                    "type": "tool_result",
                    "step": step_count,
                    "tool_name": tool_name,
                    "success": result.get("success", False),
                    "summary": self._summarize_tool_result(tool_name, result),
                    "error": result.get("error"),
                }

                result_str = json.dumps(_compact_result_for_llm(tool_name, result), ensure_ascii=False, default=str)
                if len(result_str) > 3000:
                    result_str = result_str[:3000] + "...[truncated]"
                result_parts.append(
                    f'<tool_result name="{tool_name}">\n{result_str}\n</tool_result>'
                )

            feedback = "以下是工具执行结果：\n\n" + "\n\n".join(result_parts)
            self.memory.add_message("user", feedback)

            return None
        else:
            final_text = sanitize_model_content(content)
            self.memory.add_message("assistant", final_text)
            return final_text

    # ================================================================
    # 辅助
    # ================================================================

    @staticmethod
    def _summarize_tool_result(tool_name: str, result: dict) -> str:
        """根据工具名称和结果生成人类可读的摘要"""
        if not result.get("success"):
            return f"执行失败: {result.get('error', 'Unknown')[:100]}"

        if tool_name == "fetch_historical_data":
            meta = result.get("metadata", {})
            prefix = "演示数据 " if meta.get("is_demo") else ""
            return (
                f"{prefix}获取 {meta.get('row_count', 0)} 根K线 "
                f"({meta.get('date_start', '?')} ~ {meta.get('date_end', '?')})，"
                f"涨跌幅 {meta.get('change_pct', 'N/A')}%"
            )
        elif tool_name == "calculate_technical_indicators":
            return result.get("summary", "指标计算完成")
        elif tool_name == "analyze_price_action":
            return result.get("summary", "价格分析完成")
        elif tool_name == "generate_trading_signal":
            signal = result.get("signal", "N/A")
            return f"规则信号: {signal}"
        elif tool_name == "search_finance_books":
            return f"检索到 {result.get('count', 0)} 条书籍片段"
        elif tool_name == "search_financial_web":
            return f"检索到 {result.get('count', 0)} 条网站结果"
        elif tool_name == "fetch_financial_source_url":
            return f"抓取 {result.get('source', '来源')} 页面"
        else:
            return "工具执行成功"
