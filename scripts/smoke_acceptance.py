#!/usr/bin/env python3
"""Exercise the four offline cases against an already running TradeAI server."""

from __future__ import annotations

import argparse
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


CASE_IDS = ("stock", "portfolio", "daily", "team")
TERMINAL_STATES = {"succeeded", "failed", "cancelled", "interrupted"}


def request(base_url: str, path: str, method: str = "GET", body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = Request(
        base_url.rstrip("/") + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urlopen(req, timeout=30) as response:
            payload = response.read()
            content_type = response.headers.get("content-type", "")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"{method} {path} returned {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"无法连接 {base_url}: {exc.reason}") from exc

    if "application/json" in content_type:
        return json.loads(payload)
    return payload


def wait_for_run(base_url: str, run_id: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    approval_count = 0
    while time.monotonic() < deadline:
        run = request(base_url, f"/api/v1/runs/{run_id}")
        state = run["status"]
        if state == "waiting_approval":
            request(
                base_url,
                f"/api/v1/runs/{run_id}/approvals/review",
                "POST",
                {"approved": True},
            )
            approval_count += 1
        elif state in TERMINAL_STATES:
            run["approval_count"] = approval_count
            return run
        time.sleep(0.5)
    raise RuntimeError(f"任务 {run_id} 在 {timeout:g} 秒内未结束")


def check_pages(base_url: str) -> None:
    health = request(base_url, "/api/v1/health")
    if health.get("status") != "ok":
        raise AssertionError(f"健康检查异常: {health}")

    root = request(base_url, "/")
    if not root or b"Gradio" not in root:
        raise AssertionError("根路径未返回经典 Gradio 页面")

    studio = request(base_url, "/studio/")
    if not studio or b"TradeAI" not in studio:
        raise AssertionError("扩展工作台页面未正常返回")


def check_catalog(base_url: str) -> None:
    catalog = request(base_url, "/api/v1/cases")
    found = {item["id"] for item in catalog}
    missing = set(CASE_IDS) - found
    if missing:
        raise AssertionError(f"案例目录缺少: {', '.join(sorted(missing))}")


def run_case(base_url: str, case_id: str, timeout: float) -> dict:
    draft = request(base_url, f"/api/v1/cases/{case_id}/instantiate", "POST", {})
    if draft["configuration"]["mode"] != "demo":
        raise AssertionError("验收脚本只允许创建离线演示草案")

    request_key = f"smoke-{case_id}-{time.time_ns()}"
    run = request(
        base_url,
        f"/api/v1/cases/drafts/{draft['id']}/runs",
        "POST",
        {"version": draft["version"], "request_key": request_key},
    )
    completed = wait_for_run(base_url, run["id"], timeout)
    if completed["status"] != "succeeded":
        raise AssertionError(
            f"{case_id} 执行失败: {completed['status']} {completed.get('error')}"
        )
    if not completed.get("demo"):
        raise AssertionError(f"{case_id} 未标记为离线演示")

    duplicate = request(
        base_url,
        f"/api/v1/cases/drafts/{draft['id']}/runs",
        "POST",
        {"version": draft["version"], "request_key": request_key},
    )
    if duplicate["id"] != completed["id"]:
        raise AssertionError(f"{case_id} 的重复请求创建了第二个任务")

    artifacts = request(base_url, f"/api/v1/artifacts?run_id={completed['id']}")
    if not any(item.get("slot") == "final" for item in artifacts):
        raise AssertionError(f"{case_id} 未生成最终成果")

    return {
        "case": case_id,
        "run_id": completed["id"],
        "status": completed["status"],
        "approvals": completed.get("approval_count", 0),
        "artifacts": len(artifacts),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="运行 TradeAI 离线案例验收")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=90, help="每个案例的等待秒数")
    args = parser.parse_args()

    try:
        check_pages(args.base_url)
        check_catalog(args.base_url)
        results = [run_case(args.base_url, case_id, args.timeout) for case_id in CASE_IDS]
    except (AssertionError, KeyError, RuntimeError) as exc:
        print(f"FAIL: {exc}")
        return 1

    for result in results:
        print(
            f"PASS {result['case']:<9} run={result['run_id']} "
            f"approvals={result['approvals']} artifacts={result['artifacts']}"
        )
    print("全部离线案例、幂等请求和成果检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
