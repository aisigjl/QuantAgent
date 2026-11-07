"""Short-lived, process-local storage for multi-Agent expert reports.

The risk manager receives a bounded inline preview of upstream reports.  When a
report is longer than that preview, it can read additional chunks through an
opaque artifact id.  Raw filesystem paths are never exposed as tool arguments,
so the read tool cannot be repurposed to inspect arbitrary local files.
"""

from __future__ import annotations

import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path


_ARTIFACTS: dict[str, Path] = {}
_ARTIFACTS_LOCK = threading.RLock()
# BaseAgent 会把单次工具结果限制在约 4,000 字符内，因此报告按较小分块读取，
# 确保 content 与 next_offset 元数据都能完整回传给 RiskManager。
MAX_READ_CHARS = 3_000


@dataclass(frozen=True)
class ReportArtifact:
    artifact_id: str
    label: str
    path: Path
    char_count: int


class ReportArtifactWorkspace:
    """Own a temporary directory and all report artifacts created inside it."""

    def __init__(self) -> None:
        self._tempdir: tempfile.TemporaryDirectory[str] | None = None
        self._artifact_ids: set[str] = set()

    def __enter__(self) -> "ReportArtifactWorkspace":
        self._tempdir = tempfile.TemporaryDirectory(prefix="quantagent-reports-")
        return self

    def write_report(self, label: str, content: str) -> ReportArtifact:
        if self._tempdir is None:
            raise RuntimeError("报告临时工作区尚未启动")

        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "report"
        artifact_id = uuid.uuid4().hex
        path = Path(self._tempdir.name) / f"{safe_label}-{artifact_id}.txt"
        text = str(content or "")
        path.write_text(text, encoding="utf-8")

        with _ARTIFACTS_LOCK:
            _ARTIFACTS[artifact_id] = path
            self._artifact_ids.add(artifact_id)

        return ReportArtifact(
            artifact_id=artifact_id,
            label=label,
            path=path,
            char_count=len(text),
        )

    def close(self) -> None:
        with _ARTIFACTS_LOCK:
            for artifact_id in self._artifact_ids:
                _ARTIFACTS.pop(artifact_id, None)
            self._artifact_ids.clear()
        if self._tempdir is not None:
            self._tempdir.cleanup()
            self._tempdir = None

    def __exit__(self, _exc_type, _exc, _tb) -> None:
        self.close()


def read_report_artifact(artifact_id: str, offset: int = 0, max_chars: int = 3_000) -> dict:
    """Read a registered report chunk without accepting an arbitrary file path."""
    artifact_id = str(artifact_id or "").strip()
    if not artifact_id:
        return {"success": False, "error": "artifact_id 不能为空"}

    try:
        offset = max(0, int(offset))
        max_chars = min(MAX_READ_CHARS, max(200, int(max_chars)))
    except (TypeError, ValueError):
        return {"success": False, "error": "offset 或 max_chars 参数无效"}

    with _ARTIFACTS_LOCK:
        path = _ARTIFACTS.get(artifact_id)
        if path is None or not path.is_file():
            return {"success": False, "error": "报告不存在、已过期或无权访问"}
        text = path.read_text(encoding="utf-8")

    chunk = text[offset: offset + max_chars]
    next_offset = offset + len(chunk)
    return {
        "success": True,
        "artifact_id": artifact_id,
        "offset": offset,
        "content": chunk,
        "char_count": len(text),
        "truncated": next_offset < len(text),
        "next_offset": next_offset if next_offset < len(text) else None,
    }
