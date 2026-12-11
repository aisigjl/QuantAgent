"""Point-in-time directed paths. A missing exposure is distinct from a measured zero."""

from datetime import datetime
from math import exp, log
from .factors import FactorSpec

NEWS = [
    FactorSpec(
        id="news." + key,
        name=name,
        formula=formula,
        warmup=0,
        inputs=("公告原文与营收字段", "独立披露和获知时间", "有向关系与证据版本"),
        direction="双向" if key == "event_impact" else "正",
        missing="公告尚不可用、方向冲突或实体暴露缺失时保留空值",
    )
    for key, name, formula in [
        ("event_impact", "事件影响", "营收同比 × 路径暴露 × 时效衰减"),
        ("novelty", "新颖度", "1 / (1 + 此前同一事实的独立披露数)"),
        (
            "source_consistency",
            "来源一致性",
            "与锚定事实方向一致的独立来源数 / 独立来源数",
        ),
        ("time_decay", "时效衰减", "exp(-ln(2) × 距发布时间的自然日数 / 半衰期)"),
        ("entity_exposure", "实体暴露", "逐边权重乘积，取证据完整路径的最大值"),
    ]
]


def trace_event(event, edges, cutoff, half_life=5):
    at = datetime.fromisoformat(cutoff)
    empty = {"paths": [], "values": {}, "source_count": 0}
    for key in ("published_at", "available_at"):
        if not event.get(key) or datetime.fromisoformat(event[key]) > at:
            return {**empty, "reason": "公告时间未知或尚不可用"}
    if event.get("reprint"):
        return {**empty, "reason": "锚定材料为转载，缺少可核对的原始公告"}
    change = event["current_revenue"] / event["previous_revenue"] - 1
    anchor_direction = (change > 0) - (change < 0)
    anchor_time = datetime.fromisoformat(event["available_at"])
    sources = {event["source_group"]: {anchor_direction}}
    prior_sources = set()
    if event.get("direction") is not None:
        sources[event["source_group"]].add(event["direction"])
    documents = {event["document_sha256"]: event["source_group"]}
    observations = []
    for item in event.get("confirmations", []):
        if (
            item.get("reprint")
            or not item.get("available_at")
            or not item.get("published_at")
        ):
            continue
        known = datetime.fromisoformat(item["available_at"])
        published = datetime.fromisoformat(item["published_at"])
        if not published <= known <= at:
            continue
        direction = item.get("direction")
        if direction is None or not item.get("url") or not item.get("document_sha256"):
            continue
        observations.append(
            (known, item["source_group"], item["document_sha256"], direction)
        )
    for known, publisher, digest, direction in sorted(observations):
        group = documents.setdefault(digest, publisher)
        if group != publisher:
            continue
        sources.setdefault(group, set()).add(direction)
        if known < anchor_time and group != event["source_group"]:
            prior_sources.add(group)
    if any(directions != {anchor_direction} for directions in sources.values()):
        return {
            **empty,
            "source_count": len(sources),
            "reason": "原文营收变化与标注或独立来源方向冲突",
        }
    day = at.date().isoformat()
    active = {}
    for edge in edges:
        if (
            not edge.get("available_at")
            or datetime.fromisoformat(edge["available_at"]) > at
        ):
            continue
        if edge["valid_from"] <= day and edge["version"] > active.get(
            edge["id"], {}
        ).get("version", 0):
            active[edge["id"]] = edge
    queue = [("event", [], {"event"}, 1.0)]
    paths = []
    excluded = []
    while queue:
        node, path, visited, weight = queue.pop(0)
        for e in active.values():
            if e["from"] != node or e["to"] in visited or len(path) >= 3:
                continue
            reason = None
            if e.get("valid_to") and e["valid_to"] < day:
                reason = "关系已过期"
            elif not e["reviewed"] or not e.get("evidence"):
                reason = "关系证据尚未核对"
            elif e.get("weight") is None:
                reason = "暴露权重未知"
            if reason:
                excluded.append(
                    {
                        "from": node,
                        "to": e["to"],
                        "relation": e["id"],
                        "version": e["version"],
                        "reason": reason,
                    }
                )
                continue
            new_path, exposure = path + [e], weight * e["weight"]
            paths.append({"ticker": e["to"], "edges": new_path, "exposure": exposure})
            queue.append((e["to"], new_path, visited | {e["to"]}, exposure))
    age = (at - datetime.fromisoformat(event["published_at"])).total_seconds() / 86400
    decay = exp(-log(2) * age / half_life)
    values = {}
    for path in sorted(paths, key=lambda p: p["exposure"]):
        values[path["ticker"]] = {
            "news.event_impact": change * path["exposure"] * decay,
            "news.entity_exposure": path["exposure"],
            "news.time_decay": decay,
            "news.source_consistency": 1.0,
            "news.novelty": 1 / (1 + len(prior_sources)),
        }
    return {
        "paths": paths,
        "values": values,
        "source_count": len(sources),
        "revenue_change": change,
        "excluded_edges": excluded,
        "reason": None if paths else "没有证据完整且生效的有向路径",
    }
