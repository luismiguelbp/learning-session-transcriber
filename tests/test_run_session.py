"""Tests for the pipeline orchestrator's upfront validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from learning_session_transcriber import run_session as pipeline


@pytest.fixture
def config_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Session requesting a prompt that does not exist; no step may start."""
    monkeypatch.chdir(tmp_path)
    for step in ("download_videos", "transcribe_videos", "build_main_document", "apply_prompts"):
        monkeypatch.setattr(pipeline, step, lambda _path: pytest.fail("a step started"))
    (tmp_path / "prompts.yaml").write_text("per_video: []\n", encoding="utf-8")
    path = tmp_path / "session.yaml"
    video = {"index": 1, "url": "https://example.com/v1", "postprocess_prompts": ["sumary"]}
    path.write_text(
        yaml.safe_dump({"content_name": "run", "topic": "Test", "videos": [video]}),
        encoding="utf-8",
    )
    return path


def test_run_session_rejects_unknown_step(config_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown steps: transcibe"):
        pipeline.run_session(config_path, ["download", "transcibe"])


def test_run_session_rejects_unknown_prompt_before_any_step(config_path: Path) -> None:
    with pytest.raises(ValueError, match="Unknown per_video prompts: sumary"):
        pipeline.run_session(config_path)
