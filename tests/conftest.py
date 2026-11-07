"""Make both `pytest` and `python -m pytest` resolve repository packages equally."""

from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


import pytest


@pytest.fixture(autouse=True)
def isolated_context_artifacts(monkeypatch, tmp_path):
    """Never put fake model/tool transcripts in the user's runtime data folder."""
    import agent.context as context
    monkeypatch.setattr(context, "ARTIFACT_ROOT", tmp_path / "context_artifacts")
