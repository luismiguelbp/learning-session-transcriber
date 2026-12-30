"""KISS-style integration test for the transcription step."""

from __future__ import annotations

import json
import os
from pathlib import Path
from datetime import datetime

import pytest
import yaml

from types import SimpleNamespace

from learning_session_transcriber import transcriber
from learning_session_transcriber.transcriber import _transcribe_file, transcribe_videos


def _write_session_yaml(path: Path, content_name: str) -> None:
    data = {
        "content_name": content_name,
        "topic": "Test Topic",
        "language": "es",
        "videos": [
            {
                "index": 1,
                "title": "Test Class 1",
                "url": "https://example.com/video",
            }
        ],
        "pdf": {"title": "Dummy PDF", "path": "dummy.pdf"},
    }
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


@pytest.mark.integration
def test_transcribe_videos_with_openai_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide a path to an mp4 file and call the real OpenAI API.

    If `OPENAI_API_KEY` is not configured, the test is skipped so it can
    be enabled only in environments where the API is available.
    """

    if "OPENAI_API_KEY" not in os.environ:
        pytest.skip("OPENAI_API_KEY not set; skipping OpenAI integration test")

    audio_path_env = os.getenv("TEST_AUDIO_PATH")
    if not audio_path_env:
        pytest.skip("TEST_AUDIO_PATH not set; skipping OpenAI integration test")

    audio_path = Path(audio_path_env)
    if not audio_path.is_file():
        pytest.skip(f"TEST_AUDIO_PATH does not point to a file: {audio_path}")

    monkeypatch.chdir(tmp_path)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_test_transcriber"

    session_dir = tmp_path / "sessions" / run_id
    session_dir.mkdir(parents=True, exist_ok=True)

    config_path = session_dir / "session.yaml"
    _write_session_yaml(config_path, run_id)

    outputs_root = tmp_path / "outputs" / run_id

    manifest = [
        {
            "index": 1,
            "title": "Test Class 1",
            "url": "https://example.com/video",
            "local_source": str(audio_path),
            "output_path": str(audio_path),
            "audio_path": str(audio_path),
        }
    ]
    manifest_path = outputs_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    transcribe_videos(config_path)

    files = list(outputs_root.glob("*_transcript.md"))
    assert len(files) == 1
    content = files[0].read_text(encoding="utf-8")
    assert content.strip(), "Transcript file should not be empty"

    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest_data["schema_version"] == 1
    assert manifest_data["session"]["content_name"] == run_id
    assert manifest_data["videos"][0]["transcript_path"]


def test_transcribe_videos_skips_when_all_entries_are_download_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_download_only_transcriber"
    session_dir = tmp_path / "sessions" / run_id
    session_dir.mkdir(parents=True, exist_ok=True)

    config_path = session_dir / "session.yaml"
    data = {
        "content_name": run_id,
        "topic": "Download-only session",
        "language": "es",
        "videos": [
            {
                "index": 1,
                "title": "Reference video",
                "url": "https://example.com/video",
                "download_only": True,
            }
        ],
    }
    config_path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def fail_get_client():
        raise AssertionError("_get_client should not be called for all-download-only sessions")

    monkeypatch.setattr("learning_session_transcriber.transcriber._get_client", fail_get_client)

    transcribe_videos(config_path)

    outputs_root = tmp_path / "outputs" / run_id
    transcript_files = list(outputs_root.glob("*_transcript.md"))
    assert transcript_files == []


def _fake_client(response):
    captured: dict = {}

    def create(**kwargs):
        captured.update(kwargs)
        return response

    return SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create))), captured


def test_transcribe_file_uses_languages_for_gpt_transcribe(tmp_path: Path) -> None:
    audio_path = tmp_path / "clip.mp3"
    audio_path.write_bytes(b"audio")
    client, captured = _fake_client(SimpleNamespace(text="hola"))

    text = _transcribe_file(client, "gpt-transcribe", audio_path, "es")

    assert text == "hola"
    assert captured["model"] == "gpt-transcribe"
    assert captured["languages"] == ["es"]
    assert "language" not in captured
    assert "response_format" not in captured


def test_transcribe_file_keeps_language_for_gpt4o_transcribe(tmp_path: Path) -> None:
    audio_path = tmp_path / "clip.mp3"
    audio_path.write_bytes(b"audio")
    client, captured = _fake_client(SimpleNamespace(text="hola"))

    text = _transcribe_file(client, "gpt-4o-transcribe", audio_path, "es")

    assert text == "hola"
    assert captured["language"] == "es"
    assert "languages" not in captured
    assert "response_format" not in captured


def test_transcribe_file_requests_plain_text_for_whisper(tmp_path: Path) -> None:
    audio_path = tmp_path / "clip.mp3"
    audio_path.write_bytes(b"audio")
    client, captured = _fake_client("hola")

    text = _transcribe_file(client, "whisper-1", audio_path, "es")

    assert text == "hola"
    assert captured["language"] == "es"
    assert captured["response_format"] == "text"


def test_find_cut_points_uses_last_pause_or_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cut at the last pause before the limit; without one, cut at the limit."""
    pauses = "".join(
        f"silence_end: {middle + 0.5} | silence_duration: 1.0\n" for middle in (500, 990, 2100)
    )
    monkeypatch.setattr(
        transcriber.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="2500.0\n", stderr=pauses),
    )

    assert transcriber._find_cut_points(Path("audio.mp3"), 1000) == [990.0, 1990.0]
    assert transcriber._find_cut_points(Path("audio.mp3"), 2500) == []


def test_transcribe_videos_does_not_save_empty_transcription(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "session.yaml"
    _write_session_yaml(config_path, "run")
    outputs = tmp_path / "outputs" / "run"
    outputs.mkdir(parents=True)
    audio_path = outputs / "audio.mp3"
    audio_path.write_bytes(b"audio")
    manifest = {"schema_version": 1, "videos": [{"index": 1, "audio_path": str(audio_path)}]}
    (outputs / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def fake_split(_audio_path: Path) -> list[Path]:
        chunk = tmp_path / "chunks" / "chunk_000.mp3"
        chunk.parent.mkdir()
        chunk.write_bytes(b"audio")
        return [chunk]

    monkeypatch.setattr(transcriber, "_split_audio_into_chunks", fake_split)
    client, _ = _fake_client(SimpleNamespace(text=" "))

    with pytest.raises(RuntimeError, match="empty transcription for video 1"):
        transcribe_videos(config_path, client)

    assert list(outputs.glob("*_transcript.md")) == []
