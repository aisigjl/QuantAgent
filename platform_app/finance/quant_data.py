"""Freeze an uploaded research package and verify its evidence, sessions and action ledger."""

import base64
import hashlib
from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator
from .evidence import validate_bars
from .quality import Action, fingerprint
from .rules import StrictModel, instrument


DISCLOSURE_SCOPE = "仅支持具有可比前后期营业收入的披露"


def bundle_error(errors):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=422, content={
        "code": "BUNDLE_VALIDATION_FAILED", "message": "数据包校验未通过，请修正以下问题后重试",
        "field_errors": errors,
    })


class MarketSeries(StrictModel):
    name: str
    sector: str
    source: str = Field(pattern="^https://")
    bars: list[dict] = Field(min_length=36, max_length=2000)


class EventSource(StrictModel):
    source_group: str = Field(min_length=1)
    url: str | None = Field(default=None, pattern="^https://")
    document_sha256: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")
    published_at: datetime | None
    available_at: datetime | None
    direction: Literal[-1, 0, 1] | None = None
    reprint: bool = False

    @model_validator(mode="after")
    def dated(self):
        stamps = [s for s in (self.published_at, self.available_at) if s]
        if any(s.tzinfo is None for s in stamps):
            raise ValueError("发布时间和可用时间须注明时区")
        if len(stamps) == 2 and stamps[1] < stamps[0]:
            raise ValueError("入库可用时间早于发布时间")
        return self


class Disclosure(EventSource):
    id: str
    version: int = Field(ge=1)
    title: str
    url: str = Field(pattern="^https://")
    document_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    origin: str
    previous_revenue: float = Field(gt=0)
    current_revenue: float = Field(ge=0)
    unit: str
    fact: str
    page: int = Field(ge=1)
    confirmations: list[EventSource] = Field(default_factory=list, max_length=30)
    limitation: str = ""
    exchange_record: dict = Field(default_factory=dict)


class Edge(StrictModel):
    id: str
    source: str = Field(alias="from")
    to: str
    version: int = Field(ge=1)
    basis: str = Field(min_length=1)
    weight: float | None = Field(default=None, ge=0, le=1)
    page: int = Field(ge=1)
    reviewed: bool
    available_at: datetime
    valid_from: date
    valid_to: date | None = None
    evidence: str

    @model_validator(mode="after")
    def valid(self):
        if (
            self.available_at.tzinfo is None
            or self.source == self.to
            or (self.valid_to and self.valid_to < self.valid_from)
        ):
            raise ValueError("图谱边的时区、端点或有效期无效")
        return self


class Dataset(StrictModel):
    version: int = Field(ge=1)
    markets: dict[str, MarketSeries] = Field(min_length=3, max_length=40)
    calendar: list[date] = Field(min_length=36, max_length=2000)
    universe: list[str]
    price_basis: str
    event: Disclosure
    windows: dict[str, tuple[date, date]]
    edges: list[Edge] = Field(max_length=150)
    actions: list[Action] = Field(max_length=500)
    action_checks: dict = Field(default_factory=dict)
    limitations: list[str]

    @model_validator(mode="after")
    def aligned(self):
        days = [d.isoformat() for d in self.calendar]
        if days != sorted(set(days)) or any(d.weekday() > 4 for d in self.calendar):
            raise ValueError("交易日历须升序且无重复，日期应为交易日")
        if (
            sorted(self.universe) != sorted(self.markets)
            or self.event.origin not in self.markets
        ):
            raise ValueError("证券池与行情或事件主体不一致")
        if set(self.windows) != {"train", "validation", "test"}:
            raise ValueError("请提供训练、验证、最终测试窗口")
        previous = None
        for name in ("train", "validation", "test"):
            start, end = self.windows[name]
            if (
                start > end
                or start not in self.calendar
                or end not in self.calendar
                or (previous and previous >= start)
            ):
                raise ValueError("研究窗口须在日历覆盖内并严格按时间分离")
            previous = end
        if self.calendar.index(self.windows["train"][0]) < 1:
            raise ValueError("执行窗口缺少上一交易日")
        for ticker, m in self.markets.items():
            instrument(ticker, m.name)
            if [b["date"] for b in validate_bars(m.bars)] != days:
                raise ValueError(
                    "当前组合回测需要每只证券完整覆盖共同日历，停牌日应记录零成交量"
                )
        if len({(e.id, e.version) for e in self.edges}) != len(self.edges):
            raise ValueError("同一条关系的版本重复")
        if any(e.evidence != self.event.document_sha256 for e in self.edges):
            raise ValueError("路径证据须绑定本次上传的原文")
        if len({(a.ticker, a.kind, a.effective_date) for a in self.actions}) != len(
            self.actions
        ):
            raise ValueError("同一生效日的公司行动请合并核验后导入")
        for a in self.actions:
            if a.ticker not in self.markets or (
                self.calendar[0] <= a.effective_date <= self.calendar[-1]
                and (a.effective_date not in self.calendar or a.kind != "distribution")
            ):
                raise ValueError("区间内上市、退市及缺失公司行动日的标的需要单独核验")
        return self


class DatasetUpload(StrictModel):
    @model_validator(mode="before")
    @classmethod
    def check_pdf_pair(cls, values):
        if isinstance(values, dict) and isinstance(values.get("bundle"), dict):
            event = values["bundle"].get("event")
            encoded = values.get("document_base64")
            if isinstance(event, dict) and isinstance(encoded, str) and 8 <= len(encoded) <= 16_000_000:
                try:
                    digest = hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest()
                except ValueError as exc:
                    raise ValueError("公告 PDF 编码无效，请重新选择文件") from exc
                if event.get("document_sha256") and digest != event["document_sha256"]:
                    raise ValueError("上传的公告原文 PDF 指纹与 JSON 中声明的原文指纹不一致")
        return values

    bundle: Dataset
    document_base64: str = Field(min_length=8, max_length=16_000_000)


def save_dataset(store, upload):
    bundle = upload.bundle.model_dump(mode="json", by_alias=True, exclude_none=True)
    # Preserve explicit unknown timestamps for incomplete evidence.
    for key in ("published_at", "available_at"):
        bundle["event"].setdefault(key, None)
    try:
        pdf = base64.b64decode(upload.document_base64, validate=True)
    except ValueError as exc:
        raise ValueError("公告 PDF 编码无效，请重新选择文件") from exc
    if (
        not pdf.startswith(b"%PDF-")
        or hashlib.sha256(pdf).hexdigest() != bundle["event"]["document_sha256"]
    ):
        raise ValueError("上传的公告原文 PDF 指纹与 JSON 中声明的原文指纹不一致")
    ident = fingerprint(bundle)
    saved = store.save(
        "quant_datasets",
        {"bundle": bundle, "document_base64": upload.document_base64},
        ident,
        create_once=True,
    )
    return {"id": ident, "title": saved["bundle"]["event"]["title"]}
