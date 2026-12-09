"""Read-only, single-order scenario pricing with frozen research or example quotes."""
from fastapi import APIRouter
from pydantic import Field

from .portfolio import PortfolioLimits, ex_reference, portfolio_risk, quote, risk_decision
from .rules import Proposal, StrictModel


class RiskTrial(StrictModel):
    account_id: str = "preset-balanced"
    account_version: int | None = Field(default=None, ge=1)
    source_run_id: str | None = None
    proposal: Proposal


def router(store):
    from .quant import STUDY_TOOL, load_sample, stage_result
    api = APIRouter(prefix="/api/v1/finance")

    @api.post("/risk/evaluate")
    def trial(body: RiskTrial):
        if not body.source_run_id and not body.account_id.startswith("preset-"):
            from .research_accounts import trial as live_trial
            return live_trial(store,body.account_id,body.proposal.model_dump())
        account = store.get("accounts", body.account_id, body.account_version)
        proposal = body.proposal.model_dump()
        if body.source_run_id:
            run = store.run(body.source_run_id)
            if run.get("tool_id") != STUDY_TOOL or run["status"] != "succeeded":
                raise ValueError("请选择已完成的公告研究")
            study = store.get("quant_studies", run["input"]["study_id"], run["input"]["version"])
            study["execution_id"] = run["id"]
            bundle = study["bundle"]
            risk = stage_result(store, study, "risk.evaluate")["value"]
            quotes = risk["quotes"]
            day = risk["date"]
            markets = bundle["markets"]
            ticker = body.proposal.ticker
            if ticker not in markets:
                raise ValueError("标的不在本次冻结证券池")
            news = stage_result(store, study, "graph.trace_event")["value"][day]["values"]
            decision = portfolio_risk(account["account"], proposal, quotes, day,
                PortfolioLimits.model_validate(study["settings"]["limits"]),
                {t: m["sector"] for t, m in markets.items()}, markets[ticker]["bars"][-2]["volume"],
                risk["strategy_drawdown_pct"], news)
        else:
            bundle = load_sample()
            day = bundle["calendar"][-1]
            distributions = {a["ticker"]:a for a in bundle["actions"] if a["kind"] == "distribution" and a["effective_date"] == day}
            quotes = {t: quote(t,m["bars"][-1],ex_reference(m["bars"][-2]["close"],distributions.get(t)),
                               m["bars"][-1]["close"],m["source"]) for t,m in bundle["markets"].items()}
            decision = risk_decision(account["account"], proposal, quotes, day)
        return {"date":day, "account_version":account["version"], "decision":decision}

    return api
