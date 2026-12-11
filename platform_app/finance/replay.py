"""Offline replay of an exported announcement report in a fresh local store."""

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from ..runtime import process
from ..store import Store
from ..tools import seed
from .quality import fingerprint
from .quant import ROOT, STAGES, enqueue_study


def verify_report(report, original=None):
    study = report["study"]
    saved = dict(report["summary"])
    if "disclosure_scope" in saved:
        from .quant_data import DISCLOSURE_SCOPE
        if saved.pop("disclosure_scope") != DISCLOSURE_SCOPE:
            raise ValueError("报告摘要适用范围不一致")
    metadata = {"id", "version", "updated_at", "execution_id", "fingerprint"}
    locked = {k: v for k, v in study.items() if k not in metadata}
    input_digest = fingerprint(locked)
    if any(
        digest != input_digest
        for digest in (study["id"], study["fingerprint"], saved["study_id"])
    ):
        raise ValueError("冻结输入指纹不一致")
    if set(report["stages"]) != set(STAGES):
        raise ValueError("缺少或多出计算环节")
    if set(saved["stages"]) != set(STAGES):
        raise ValueError("摘要记录的计算环节不完整")
    for key, value in report["stages"].items():
        if fingerprint(value) != saved["stages"][key]:
            raise ValueError(STAGES[key] + "的导出内容与指纹不一致")
    if fingerprint([input_digest, saved["stages"]]) != saved["fingerprint"]:
        raise ValueError("研究报告指纹不一致")

    source_digest = study["bundle"]["event"]["document_sha256"]
    if "document_base64" in report:
        embedded = base64.b64decode(report["document_base64"], validate=True)
        if hashlib.sha256(embedded).hexdigest() != source_digest:
            raise ValueError("报告内的公告原文指纹不一致")
        if original is None:
            original = embedded
    if original is None and not study["settings"].get("dataset_id"):
        original = (ROOT / "annual-summary.pdf").read_bytes()
    if original is None or hashlib.sha256(original).hexdigest() != source_digest:
        raise ValueError("请提供与该研究匹配的公告 PDF")

    with TemporaryDirectory(prefix="announcement-replay-") as directory:
        store = Store(Path(directory) / "replay.sqlite")
        seed(store)
        queued = enqueue_study(store, locked)
        process(store, store.claim())
        run = store.run(queued["id"])
        if run["status"] != "succeeded":
            raise ValueError(run.get("error") or "离线复算失败")
        actual = store.read_artifact(run["artifact_id"], run["id"])["data"]
        for key in STAGES:
            if actual["stages"][key] != saved["stages"][key]:
                raise ValueError(STAGES[key] + "的复算指纹不一致")
        # Object revision numbers are local to each database.
        if {**actual, "study_version": saved["study_version"]} != saved or saved[
            "study_version"
        ] != study["version"]:
            raise ValueError("复算后的角色交接、报告摘要或版本记录不一致")
    return {
        "fingerprint": actual["fingerprint"],
        "document_sha256": source_digest,
        "stages": actual["stages"],
    }


def main():
    parser = argparse.ArgumentParser(
        description="在空白本地数据库中复算公告研究并核对六个计算环节"
    )
    parser.add_argument("report", type=Path, help="导出的完整研究 JSON")
    parser.add_argument("--source", type=Path, help="旧版报告对应的公告 PDF")
    args = parser.parse_args()
    try:
        result = verify_report(
            json.loads(args.report.read_text()),
            args.source.read_bytes() if args.source else None,
        )
    except (KeyError, ValueError, TypeError, OSError) as exc:
        print(f"复核失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
