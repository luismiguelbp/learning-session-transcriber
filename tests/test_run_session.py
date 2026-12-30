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


def _write_session(tmp_path: Path, **video_fields) -> Path:
    path = tmp_path / "session.yaml"
    video = {"index": 1, "url": "https://example.com/v1", **video_fields}
    path.write_text(
        yaml.safe_dump({"content_name": "run", "topic": "Test", "videos": [video]}),
        encoding="utf-8",
    )
    (tmp_path / "prompts.yaml").write_text("per_video: []\n", encoding="utf-8")
    return path


def test_run_session_stops_when_main_document_cannot_be_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prompts must not run on an outdated main document."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(pipeline, "apply_prompts", lambda _path: pytest.fail("prompts started"))

    with pytest.raises(FileNotFoundError):
        pipeline.run_session(_write_session(tmp_path), ["synthesize", "prompts"])


def test_run_session_skips_synthesis_for_download_only_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    pipeline.run_session(_write_session(tmp_path, download_only=True), ["synthesize", "prompts"])
