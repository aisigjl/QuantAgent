"""A frozen announcement study, its audited skills and read-only research reports."""

import hashlib
import inspect
import re
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, model_validator

from .factors import (
    FACTORS,
    factor_spec,
    factor_series,
    evaluate_factor,
    technical,
    point_in_time_technicals,
    holding_return,
    combine_factors,
)
from .news_factors import NEWS, trace_event
from .portfolio import (
    PortfolioLimits,
    StrategySpec,
    backtest,
    quote,
    ex_reference,
    risk_decision,
    selection,
    portfolio_risk,
)
from .quality import fingerprint
from .rules import Proposal, StrictModel, RULE_VERSION, evaluate, fees, validate_quote
from .evidence import validate_bars
from .quant_data import DatasetUpload, save_dataset, DISCLOSURE_SCOPE, bundle_error
from uuid import uuid4
from .strategy import Strategy, signals_for
from fastapi.responses import Response
import base64

ROOT = Path(__file__).resolve().parents[2] / "examples" / "announcement-research"
STAGES = {
    "graph.trace_event": "事件传导",
    "factor.compute": "因子面板",
    "factor.evaluate": "因子检验",
    "strategy.build": "策略定义",
    "strategy.backtest": "组合回测",
    "risk.evaluate": "账户复核",
}
STUDY_TOOL = "research.announcement"
ARGUMENTS = {
    "type": "object",
    "properties": {
        "study_id": {"type": "string"},
        "version": {"type": "integer", "minimum": 1},
    },
    "required": ["study_id", "version"],
    "additionalProperties": False,
}
STAGE_ARGUMENTS = {
    **ARGUMENTS,
    "properties": {
        **ARGUMENTS["properties"],
        "upstream_run_id": {
            "type": "string",
            "description": "独立调用时，可引用同一冻结研究已完成报告中的上游计算。",
        },
    },
}
TOOLS = [
    {
        "id": key,
        "name": name,
        "kind": "quant",
        "enabled": True,
        "description": name + "，按冻结研究版本计算。",
        "input_schema": ARGUMENTS if key == STUDY_TOOL else STAGE_ARGUMENTS,
    }
    for key, name in {**STAGES, STUDY_TOOL: "公告量化研究"}.items()
]


class AgentArtifact(StrictModel):
    role: Literal["情报分析师", "技术分析师", "风控总监"]
    inputs: list[str]
    outputs: list[str]
    version: int = 1


class StrategyText(StrictModel):
    description: str = Field(min_length=1, max_length=240)


def parse_strategy_description(text):
    cleaned = re.sub(r"[\s，,。]+", "", text)
    # ASR may return either digits or ordinary Mandarin numerals.
    digits = "零一二三四五六七八九"

    def spoken_number(match):
        token = match.group().replace("两", "二")
        if "十" in token:
            tens, _, units = token.partition("十")
            if (
                token.count("十") != 1
                or len(tens) > 1
                or tens == "零"
                or len(units) > 1
            ):
                return token
            tens_value = digits.index(tens) if tens else 1
            units_value = digits.index(units) if units else 0
            return str(tens_value * 10 + units_value)
        return str(digits.index(token)) if len(token) == 1 else token

    cleaned = re.sub("[零一二三四五六七八九十两]+", spoken_number, cleaned)
    match = re.fullmatch(
        r"按([1-9]\d{0,2})日(动量|收益)排名选前(\d{1,2})只每(\d{1,2})个交易日调仓",
        cleaned,
    )
    if not match:
        raise ValueError(
            "当前可解析“按20日动量排名选前2只，每5个交易日调仓”。请明确窗口、股数和调仓间隔。"
        )
    window, _, count, period = match.groups()
    days = int(window)
    base = "return_5d" if days == 5 else "return_20d"
    parameters = {} if days in (5, 20) else {"window": days}
    resolved = factor_spec(base, parameters)
    spec = StrategySpec(
        mode="rank",
        factor=resolved.id,
        count=int(count),
        rebalance=int(period),
    )
    return {
        "spec": spec.model_dump(),
        "factor": "tech." + base,
        "factor_parameters": parameters,
        "description": f"按{window}日收益率降序选前{count}只，每{period}个交易日调仓，信号按收盘价计算，下期执行。",
    }


from .execution import Options, freeze

class StudyRequest(Options):
    request_key: str | None = Field(
        default=None, min_length=1, max_length=100, exclude=True
    )
    client_request_id: str | None = Field(default=None, min_length=1, max_length=100, exclude=True)
    force_new: bool = Field(default=False, exclude=True)
    user_raw_prompt: str | None = Field(default=None, min_length=1, max_length=240, exclude=True)
    dataset_id: str | None = Field(default=None,max_length=100)
    source_type: str | None = None
    event_ingest_id: str | None = None
    pool_id: str | None = None
    tickers: list[str] = Field(default_factory=list, max_length=30)
    factor: str = "tech.return_20d"
    mounted_skill_ids: list[str] | None = Field(default=None, exclude=True, max_length=256)
    workshop_selection: dict | None = Field(default=None, exclude=True)
    factor_parameters: dict[str, int] = Field(default_factory=dict, max_length=3)
    weights: dict[str, float] = Field(default_factory=dict, max_length=8)
    top_n: int = Field(default=2, ge=1, le=20)
    rebalance: int = Field(default=5, ge=1, le=60)
    half_life: float = Field(default=5, gt=0, le=365)
    account_id: str = "preset-balanced"
    account_version: int | None = Field(default=None, ge=1)
    proposal: Proposal = Field(
        default_factory=lambda: Proposal(
            ticker="000001", action="buy", quantity=10000, stop_price=8
        )
    )
    limits: PortfolioLimits = Field(default_factory=PortfolioLimits)

    @model_validator(mode="after")
    def validate_inputs(self):
        allowed = {x.id for x in FACTORS + NEWS}
        if self.weights and (
            len(self.weights) < 2
            or set(self.weights) - allowed
            or any(abs(w) > 100 or w == 0 for w in self.weights.values())
        ):
            raise ValueError("多因子组合需选择2到8个正式因子并给出非零权重")
        if self.factor not in {x.id for x in FACTORS} or len(set(self.tickers)) != len(
            self.tickers
        ):
            raise ValueError("因子或证券池无效")
        if self.factor_parameters:
            if self.weights:
                raise ValueError("为单因子调整窗口时，请取消组合因子")
            factor_spec(self.factor.removeprefix("tech."), self.factor_parameters)
        return self


def load_sample():
    data = json.loads((ROOT / "snapshot.json").read_text())
    if (
        hashlib.sha256((ROOT / "annual-summary.pdf").read_bytes()).hexdigest()
        != data["event"]["document_sha256"]
    ):
        raise ValueError("原文指纹不一致")
    for ticker, market in data["markets"].items():
        bars = validate_bars(market["bars"])
        if [bar["date"] for bar in bars] != data["calendar"]:
            raise ValueError("行情与冻结交易日历不一致：" + ticker)
        if data["action_checks"][ticker]["max_error"] > 0.002:
            raise ValueError("后复权核对不通过，请补充公司行动后重新冻结")
    return data


def strategy_directory():
    records = []
    for kind, name, rule in [
        ("ma_cross", "均线交叉", "短均线上穿长均线时买入，下穿时卖出。"),
        (
            "breakout",
            "区间突破",
            "收盘价突破此前长窗口最高收盘价时买入，跌破此前短窗口最低收盘价时卖出。",
        ),
    ]:
        records.append(
            {
                "id": kind,
                "name": name,
                "version": 1,
                "scope": "单证券策略实验",
                "parameters": Strategy(kind=kind).model_dump(),
                "rule": rule,
                "implementation": inspect.getsource(signals_for),
            }
        )
    for mode, name, rule in [
        ("timing", "动量择时", "在调仓日选取因子值大于零的全部证券。"),
        ("rank", "动量排序", "因子值降序排列，选前 N 只；并列时按证券代码排序。"),
        ("reversal", "反转排序", "因子值升序排列，选前 N 只；并列时按证券代码排序。"),
        (
            "overlay",
            "事件过滤",
            "排除公告影响低于阈值的证券，再按技术因子降序选前 N 只。缺少事件暴露的证券保留。",
        ),
        ("equal", "等权基准", "在调仓日选取整个证券池，并按同一风险约束分配资金。"),
    ]:
        spec = StrategySpec(mode=mode)
        records.append(
            {
                "id": mode,
                "name": name,
                "version": spec.version,
                "scope": "多证券公告研究",
                "parameters": spec.model_dump(),
                "rule": rule,
                "implementation": inspect.getsource(selection),
            }
        )
    return records


def catalog():
    return {
        "factors": [f.model_dump() for f in FACTORS + NEWS],
        "strategy_specs": strategy_directory(),
        "strategies": [
            "均线交叉",
            "区间突破",
            "动量择时",
            "动量排序",
            "反转排序",
            "事件过滤",
        ],
        "code": {
            name: inspect.getsource(fn)
            for name, fn in [
                ("factor.compute", technical),
                ("factor.series", factor_series),
                ("factor.spec", factor_spec),
                ("factor.evaluate", evaluate_factor),
                ("graph.trace_event", trace_event),
                ("strategy.build", selection),
                ("strategy.backtest", backtest),
                ("risk.evaluate", risk_decision),
                ("portfolio.risk", portfolio_risk),
                ("account.evaluate", evaluate),
                ("execution.fees", fees),
                ("quote.validate", validate_quote),
                ("execution.quote", quote),
                ("execution.ex_reference", ex_reference),
                ("corporate_actions.adjust", point_in_time_technicals),
                ("labels.return", holding_return),
                ("factor.combine", combine_factors),
            ]
        },
    }


def stage_result(store, study, key):
    ident = study["execution_id"] + "." + key
    result = store.get("quant_stages", ident)
    if (
        result["input_hash"] != study["fingerprint"]
        or fingerprint(result["value"]) != result["output_hash"]
    ):
        raise ValueError("上游产物与当前快照不一致")
    return result


def record_holdout(store, study):
    from ..store import now

    run_id = study["execution_id"]
    window = study["bundle"]["windows"]["test"]
    universe = study["bundle"]["universe"]
    with store.db() as db:
        # Serialize first exposure and its history across concurrent workers.
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM objects WHERE kind='quant_exposures' AND id=?", (run_id,)
        ).fetchone():
            return
        prior = []
        for row in db.execute(
            "SELECT body FROM objects WHERE kind='quant_exposures' ORDER BY rowid"
        ):
            item = json.loads(row["body"])
            if (
                item["window"][0] <= window[1]
                and window[0] <= item["window"][1]
                and set(item["universe"]).intersection(universe)
            ):
                prior.append(item["run_id"])
        value = {
            "id": run_id,
            "version": 1,
            "updated_at": now(),
            "run_id": run_id,
            "window": window,
            "universe": universe,
            "prior_runs": prior,
        }
        db.execute(
            "INSERT INTO objects VALUES ('quant_exposures', ?, 1, ?)",
            (run_id, json.dumps(value)),
        )


def calculate(store, study, key):
    data, cfg = study["bundle"], study["settings"]
    chosen_factor = study.get("active_factor") or (
        "multi.weighted_rank" if cfg.get("weights") else cfg["factor"]
    )
    days, markets = data["calendar"], data["markets"]

    def upstream(name):
        try:
            return stage_result(store, study, name)["value"]
        except KeyError:
            source_id = study.get("upstream_run_id")
            if not source_id:
                raise ValueError(
                    "缺少上游产物 "
                    + name
                    + "，请传入同一研究的 upstream_run_id 或先运行完整公告研究"
                ) from None
            return stage_result(store, {**study, "execution_id": source_id}, name)[
                "value"
            ]

    if key == "graph.trace_event":
        return {
            day: trace_event(
                data["event"], data["edges"], day + "T15:00:00+08:00", cfg["half_life"]
            )
            for day in days
        }
    if key == "factor.compute":
        graph = upstream("graph.trace_event")
        custom = (
            (cfg["factor"].removeprefix("tech."), cfg["factor_parameters"])
            if cfg.get("factor_parameters")
            else None
        )
        by_ticker = {
            t: point_in_time_technicals(
                m["bars"], [a for a in data["actions"] if a["ticker"] == t], custom
            )
            for t, m in markets.items()
        }
        panel = {
            d: {
                t: {**by_ticker[t][d], **graph[d]["values"].get(t, {})} for t in markets
            }
            for d in days
        }
        if study.get("workshop_parts"):
            from .workshop import scores
            values = scores(data, study["workshop_parts"], cfg["half_life"])
            for d in days:
                for t in markets:
                    panel[d][t][chosen_factor] = values[d][t]
        if cfg.get("weights"):
            for rows in panel.values():
                for ticker, value in combine_factors(rows, cfg["weights"]).items():
                    rows[ticker][chosen_factor] = value
        return panel
    if key == "strategy.build":
        return {
            mode: StrategySpec(
                mode=mode,
                count=cfg["top_n"],
                rebalance=cfg["rebalance"],
                factor=chosen_factor,
            ).model_dump()
            for mode in ["timing", "rank", "reversal", "overlay", "equal"]
        }
    if key == "risk.evaluate":
        last = days[-1]
        distributions = {
            a["ticker"]: a
            for a in data["actions"]
            if a["kind"] == "distribution" and a["effective_date"] == last
        }
        quotes = {
            t: quote(
                t,
                m["bars"][-1],
                ex_reference(m["bars"][-2]["close"], distributions.get(t)),
                m["bars"][-1]["close"],
                m["source"],
            )
            for t, m in markets.items()
        }
        backtests = upstream("strategy.backtest")
        ticker = cfg["proposal"]["ticker"]
        decision = portfolio_risk(
            study["account"]["account"],
            cfg["proposal"],
            quotes,
            last,
            PortfolioLimits.model_validate(cfg["limits"]),
            {t: m["sector"] for t, m in markets.items()},
            markets[ticker]["bars"][-2]["volume"] if ticker in markets else 0,
            backtests["overlay"]["equity"][-1]["drawdown_pct"],
            upstream("graph.trace_event")[last]["values"],
        )
        return {
            "date": last,
            "strategy_drawdown_pct": backtests["overlay"]["equity"][-1]["drawdown_pct"],
            "account_version": study["account"]["version"],
            "account_id": study["account"]["id"],
            "quotes": quotes,
            "decision": decision,
            "basis": "所选账户版本按样例末日收盘价进行情景估值",
        }
    factors = upstream("factor.compute")

    def panel(factor):
        return {
            d: {t: row.get(factor) for t, row in vals.items()}
            for d, vals in factors.items()
        }

    if key == "factor.evaluate":
        return {
            factor: {
                name: [
                    evaluate_factor(
                        panel(factor), markets, days, win, h, data["actions"]
                    )
                    for h in [5, 20]
                ]
                for name, win in data["windows"].items()
            }
            for factor in [chosen_factor, "news.event_impact"]
        }
    if key == "strategy.backtest":
        record_holdout(store, study)
        specs, graph, values = (
            upstream("strategy.build"),
            upstream("graph.trace_event"),
            panel(chosen_factor),
        )
        limits = PortfolioLimits.model_validate(cfg["limits"])
        results = {}
        for mode, definition in specs.items():
            spec = StrategySpec.model_validate(definition)
            results[mode] = backtest(
                data, values, graph, spec, data["windows"]["test"], limits=limits
            )
            results[mode]["panel_hash"] = fingerprint(values)
            results[mode]["stress_return_pct"] = backtest(
                data,
                values,
                graph,
                spec,
                data["windows"]["test"],
                limits=limits,
                stress=True,
            )["return_pct"]
        # Walk-forward uses only development dates. Each fold chooses the strategy
        # on the preceding 20 sessions and starts its next 5 sessions in cash.
        dev = [
            d
            for d in days
            if data["windows"]["train"][0] <= d <= data["windows"]["validation"][1]
        ]
        folds = []
        for i in range(20, len(dev) - 4, 5):
            train, test = [dev[i - 20], dev[i - 1]], [dev[i], dev[i + 4]]
            ranked = {}
            for name in ("timing", "rank", "reversal", "overlay"):
                spec = StrategySpec.model_validate(specs[name])
                ranked[name] = backtest(
                    data, values, graph, spec, train, limits=limits
                )["return_pct"]
            winner = min(ranked, key=lambda k: (-ranked[k], k))
            validation = backtest(
                data,
                values,
                graph,
                StrategySpec.model_validate(specs[winner]),
                test,
                limits=limits,
            )
            folds.append(
                {
                    "train": train,
                    "forward": test,
                    "candidates": ranked,
                    "selected": winner,
                    "return_pct": validation["return_pct"],
                }
            )
        for result in results.values():
            result["development_folds"] = folds
        return results
    raise ValueError("未知量化工具")


def run_stage(store, run, tool_id, args):
    study = store.get("quant_studies", args["study_id"], args["version"])
    study["execution_id"] = run["id"]
    if run.get("tool_id") != STUDY_TOOL:
        study["execution_id"] += "." + study["fingerprint"]
    if args.get("upstream_run_id"):
        source = store.run(args["upstream_run_id"])
        if (
            source.get("tool_id") != STUDY_TOOL
            or source["status"] != "succeeded"
            or source["input"]
            != {"study_id": args["study_id"], "version": args["version"]}
        ):
            raise ValueError("上游任务必须是同一份冻结研究的已完成报告")
        study["upstream_run_id"] = source["id"]
    if study["code"] != catalog()["code"]:
        raise ValueError("计算实现已升级，原报告仍可查看；请派生新研究")
    if tool_id != STUDY_TOOL:
        try:
            result = stage_result(store, study, tool_id)
        except KeyError:
            value = calculate(store, study, tool_id)
            result = store.save(
                "quant_stages",
                {
                    "input_hash": study["fingerprint"],
                    "output_hash": fingerprint(value),
                    "input": args,
                    "value": value,
                },
                study["execution_id"] + "." + tool_id,
            )
        output = {
            "stage": tool_id,
            "fingerprint": result["output_hash"],
            "input_hash": result["input_hash"],
        }
        if run.get("tool_id") != STUDY_TOOL:
            output["value"] = result["value"]
        return output
    from ..tools import execute

    stages = {}
    for key in STAGES:
        if store.run(run["id"])["status"] == "cancelled":
            raise ValueError("研究已取消")
        result = execute(store, run, key, key, args)
        if not result["success"]:
            raise ValueError(STAGES[key] + "失败：" + result["error"])
        stages[key] = result["data"]["fingerprint"]

    def artifact(role, inputs, outputs):
        return AgentArtifact(
            role=role, inputs=inputs, outputs=[stages[k] for k in outputs]
        ).model_dump()

    roles = [
        artifact(
            "情报分析师",
            [study["bundle"]["event"]["document_sha256"]],
            ["graph.trace_event"],
        ),
        artifact(
            "技术分析师",
            [stages["graph.trace_event"]],
            [
                "factor.compute",
                "factor.evaluate",
                "strategy.build",
                "strategy.backtest",
            ],
        ),
        artifact(
            "风控总监",
            [stages["strategy.backtest"], fingerprint(study["account"])],
            ["risk.evaluate"],
        ),
    ]
    data = study["bundle"]
    fields = len(data["markets"]) * len(data["calendar"])
    active = study.get("active_factor") or (
        "multi.weighted_rank"
        if study["settings"].get("weights")
        else study["settings"]["factor"]
    )
    panel = stage_result(store, study, "factor.compute")["value"]
    graph = stage_result(store, study, "graph.trace_event")["value"][
        data["calendar"][-1]
    ]
    checks = stage_result(store, study, "factor.evaluate")["value"][active][
        "validation"
    ][0]
    quality = {
        "expected_bars": fields,
        "actual_bars": sum(len(m["bars"]) for m in data["markets"].values()),
        "factor_valid": sum(
            row.get(active) is not None
            for rows in panel.values()
            for row in rows.values()
        ),
        "independent_sources": graph["source_count"],
        "validation_rank_icir_5d": checks["rank_icir"],
        "validation_valid_dates": checks["valid_dates"],
    }
    return {
        "quality": quality,
        "report_type": "quant_research",
        "study_id": study["id"],
        "study_version": study["version"],
        "fingerprint": fingerprint([study["fingerprint"], stages]),
        "stages": stages,
        "roles": roles,
        "summary": "已完成事件传导、因子检验、同因子策略比较和账户复核。单一事件的有效性样本不足。",
    }


def enqueue_study(store, locked, request_key=None, *, mounted_skills_snapshot=None, nl_config=None, reuse_hash=None, force_new=False):
    from ..runtime import snapshot

    mark = fingerprint(locked)
    study = store.save(
        "quant_studies", {**locked, "fingerprint": mark}, mark, create_once=True
    )
    frozen = snapshot(store, STUDY_TOOL)
    for key in STAGES:
        frozen["tools"].update(snapshot(store, key)["tools"])
    run = store.new_run(
        {
            "mounted_skills_snapshot": mounted_skills_snapshot,
            "nl_config": nl_config,
            "title": "公告研究 · " + locked["bundle"]["event"]["title"],
            "context": {
                "ticker": locked["settings"]["proposal"]["ticker"],
                "as_of": locked["bundle"]["calendar"][-1],
                "account_id": locked["account"]["id"],
                "account_version": locked["account"]["version"],
            },
            "tool_id": STUDY_TOOL,
            "input": {"study_id": mark, "version": study["version"]},
            "snapshot": frozen,
        },
        "quant-submit:" + request_key if request_key else None,
        reuse_hash=reuse_hash, force_new=force_new,
    )
    if run.get("tool_id") != STUDY_TOOL or "study_id" not in run["input"]:
        raise ValueError("提交标识已被其他任务使用")
    if request_key and run["input"]["study_id"] != mark:
        prior = store.get(
            "quant_studies", run["input"]["study_id"], run["input"]["version"]
        )
        if prior["settings"] != locked["settings"]:
            raise ValueError("提交标识已经用于其他研究参数，请重新提交")
    if request_key and run.get("nl_config") != nl_config:
        raise ValueError("提交标识已经用于其他研究参数，请重新提交")
    return run


def router(store):
    api = APIRouter(prefix="/api/v1/finance/quant")

    @api.post("/parse")
    def parse(body: StrategyText):
        return parse_strategy_description(body.description)

    @api.get("/catalog")
    def definitions():
        return catalog()

    @api.get("/sample")
    def sample(dataset_id: str | None = None):
        from .market import POOLS
        if dataset_id in POOLS and dataset_id!="builtin_pingan_frozen":
            from .live_research import pool_sample
            return pool_sample(store,dataset_id)
        if dataset_id=="builtin_pingan_frozen":
            dataset_id=None
        data = (
            store.get("quant_datasets", dataset_id)["bundle"]
            if dataset_id
            else load_sample()
        )
        return {
            k: data[k]
            for k in ["event", "universe", "calendar", "windows", "limitations"]
        } | {
            "catalog": catalog(),
            "names": {t: m["name"] for t, m in data["markets"].items()},
            "closing_prices": {t: m["bars"][-1]["close"] for t, m in data["markets"].items() if m["bars"]},
        }

    @api.post("/datasets")
    def upload(body: DatasetUpload):
        try:
            return save_dataset(store, body)
        except ValueError as exc:
            return bundle_error([{"field": "announcement_pdf", "reason": str(exc)}])

    @api.get("/datasets")
    def datasets():
        return [
            {"id": r["id"], "title": r["bundle"]["event"]["title"]}
            for r in store.list("quant_datasets")
        ]

    @api.get("/datasets/{dataset_id}/source")
    def dataset_source(dataset_id: str):
        saved = store.get("quant_datasets", dataset_id)
        return Response(
            base64.b64decode(saved["document_base64"]), media_type="application/pdf"
        )

    @api.get("/template")
    def template():
        return load_sample()

    @api.get("/source")
    def source():
        return FileResponse(ROOT / "annual-summary.pdf", media_type="application/pdf")

    @api.post("/runs")
    def launch(body: StudyRequest, idempotency_key: str | None = Header(None, alias="Idempotency-Key", min_length=1, max_length=100)):

        from .market import POOLS
        if body.event_ingest_id or body.pool_id or body.dataset_id in POOLS and body.dataset_id!="builtin_pingan_frozen":
            from .live_research import launch as launch_live
            return launch_live(store,body,idempotency_key or body.client_request_id)
        if body.dataset_id=="builtin_pingan_frozen":
            body.dataset_id=None
        data = (
            store.get("quant_datasets", body.dataset_id)["bundle"]
            if body.dataset_id
            else load_sample()
        )
        chosen = body.tickers or data["universe"]
        if (
            len(chosen) < 3
            or not set(chosen) <= set(data["markets"])
            or body.top_n > len(chosen)
        ):
            raise ValueError("至少选择三只样本证券，选股数不能超过证券池")
        data["markets"] = {t: data["markets"][t] for t in chosen}
        data["universe"] = chosen
        from .research_accounts import describe
        acct = describe(store,body.account_id) if body.account_id=="real_synced" else store.get("accounts", body.account_id, body.account_version)
        registry = catalog()
        selected = factor_spec(
            body.factor.removeprefix("tech."), body.factor_parameters
        )
        if selected.id != body.factor:
            registry["factors"].append(selected.model_dump())
        freeze(data,body.model_dump())
        locked = {
            "active_factor": "multi.weighted_rank" if body.weights else selected.id,
            "bundle": data,
            "account": acct,
            "settings": {k:v for k,v in body.model_dump().items() if k not in Options.model_fields or "execution_options" in data},
            "catalog": registry["factors"],
            "strategy_catalog": registry["strategy_specs"],
            "code": registry["code"],
            "risk_version": RULE_VERSION,
        }
        if body.workshop_selection:
            from .workshop import Selection, resolve
            locked["workshop_parts"] = resolve(store, Selection.model_validate(body.workshop_selection))
            locked["active_factor"] = "workshop.selection"
            from .fundamentals import align,FIELDS
            if any(any(k in (p["expression"] or "") for k in FIELDS) for p in locked["workshop_parts"]):align(store,data)
            if any("news_driven_score" in (p["expression"] or "") for p in locked["workshop_parts"]):
                from .company_graph import align as align_events
                align_events(store,data)
        nl_config = None
        if body.user_raw_prompt:
            parsed = parse_strategy_description(body.user_raw_prompt)
            nl_config = {"user_raw_prompt": body.user_raw_prompt, "parsed_rule_summary": parsed["description"]}
        key = idempotency_key or body.client_request_id or body.request_key or uuid4().hex
        from .skills_center import mounted
        skills = mounted(store, body.mounted_skill_ids)
        input_hash = fingerprint([locked, nl_config, skills])
        return enqueue_study(store, locked, key, mounted_skills_snapshot=skills, nl_config=nl_config,
                             reuse_hash=input_hash, force_new=body.force_new)


    @api.get("/runs/{run_id}")
    def report(run_id: str):
        run = store.run(run_id)
        if run.get("tool_id") != STUDY_TOOL or run["status"] != "succeeded":
            raise ValueError("研究尚未生成报告")
        study = store.get(
            "quant_studies", run["input"]["study_id"], run["input"]["version"]
        )
        study["execution_id"] = run_id
        summary = store.read_artifact(run["artifact_id"], run_id)["data"]
        exposure = store.get("quant_exposures", run_id)
        outputs = {k: stage_result(store, study, k) for k in STAGES}
        hashes = {k: stage["output_hash"] for k, stage in outputs.items()}
        if hashes != summary["stages"] or fingerprint([study["fingerprint"], hashes]) != summary["fingerprint"]:
            raise ValueError("报告摘要与阶段指纹不一致")
        from .confidence import report_evidence
        cfg=study["settings"]
        chosen=study.get("active_factor") or next(iter(outputs["factor.evaluate"]["value"]))
        ev=outputs["factor.evaluate"]["value"][chosen]["test"][0]
        folds=outputs["strategy.backtest"]["value"]["rank"]["development_folds"]
        ratios=[f["return_pct"]/5/(f["candidates"][f["selected"]]/20) for f in folds if isinstance(f,dict) and f.get("candidates",{}).get(f.get("selected"),0)>0]
        evidence=report_evidence(study["bundle"],[r["rank_ic"] for r in ev["daily"]],sum(ratios)/len(ratios) if ratios else None,study.get("workshop_parts") or [{"id":chosen}],cfg)
        return {
            **evidence,
            "summary": {**summary, "disclosure_scope": DISCLOSURE_SCOPE},
            "mounted_skills_snapshot": run.get("mounted_skills_snapshot"),
            "data_package": {"limitations": [*study["bundle"]["limitations"], DISCLOSURE_SCOPE]},
            "announcement": {"limitation": DISCLOSURE_SCOPE},
            "nl_config": run.get("nl_config") or {"user_raw_prompt": None, "parsed_rule_summary": None},
            "study": study,
            "previously_exposed": bool(exposure["prior_runs"]),
            "stages": {k: stage["value"] for k, stage in outputs.items()},
        }

    @api.get("/runs/{run_id}/export")
    def export(run_id: str):
        result = report(run_id)
        dataset_id = result["study"]["settings"].get("dataset_id")
        if dataset_id:
            encoded = store.get("quant_datasets", dataset_id)["document_base64"]
        else:
            encoded = base64.b64encode(
                (ROOT / "annual-summary.pdf").read_bytes()
            ).decode("ascii")
        digest = hashlib.sha256(base64.b64decode(encoded, validate=True)).hexdigest()
        if digest != result["study"]["bundle"]["event"]["document_sha256"]:
            raise ValueError("公告原文与研究快照不一致")
        return JSONResponse(
            {**result, "document_base64": encoded},
            headers={
                "Content-Disposition": f'attachment; filename="announcement-research-{run_id}.json"'
            },
        )

    return api
