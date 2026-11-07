"""Pydantic contracts shared by evaluation datasets, scorers and reports."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


class EvalCase(BaseModel):
    id: str
    category: str
    prompt: str
    expected_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    required_evidence: list[str] = Field(default_factory=list)
    max_steps: int = Field(default=10, ge=1)
    success_criteria: dict[str, Any] = Field(default_factory=dict)

    @field_validator("expected_tools", "forbidden_tools", "required_evidence")
    @classmethod
    def unique_items(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip() for item in value if item.strip()))


class EvalResult(BaseModel):
    case_id: str
    success: bool
    task_success: bool
    tool_precision: float = Field(ge=0, le=1)
    tool_recall: float = Field(ge=0, le=1)
    parameter_valid_rate: float = Field(ge=0, le=1)
    citation_correctness: float = Field(ge=0, le=1)
    recovered: bool = False
    latency_ms: float = Field(default=0, ge=0)
    token_usage: int = Field(default=0, ge=0)
    steps: int = Field(default=0, ge=0)
    errors: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EvalSummary(BaseModel):
    evaluated_cases: int = 0
    task_success_rate: float | None = None
    tool_precision: float | None = None
    tool_recall: float | None = None
    parameter_valid_rate: float | None = None
    citation_correctness: float | None = None
    recovery_rate: float | None = None
    average_steps: float | None = None
    p50_latency_ms: float | None = None
    p95_latency_ms: float | None = None
    average_tokens: float | None = None
    status: str = "not_run"
