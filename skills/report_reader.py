"""Constrained reader for short-lived multi-Agent report artifacts."""

from agent.report_artifacts import read_report_artifact


def read_analysis_artifact(
    artifact_id: str,
    offset: int = 0,
    max_chars: int = 3_000,
) -> dict:
    """Return one chunk from an artifact registered for the active pipeline."""
    return read_report_artifact(artifact_id, offset=offset, max_chars=max_chars)
