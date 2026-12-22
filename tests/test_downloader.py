"""KISS-style tests for the downloader step."""

from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace

import pytest
import yaml

from learning_session_transcriber import downloader


def _write_session_yaml(
    path: Path,
    content_name: str,
    url: str,
    *,
    download_only: bool = False,
) -> None:
    data = {
        "content_name": content_name,
        "topic": "Test Topic",
        "videos": [
            {
                "index": 1,
                "title": "Test Class 1",
                "url": url,
                "download_only": download_only,
            }
        ],
        "pdf": {"title": "Dummy PDF", "path": "dummy.pdf"},
    }
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_download_videos_uses_url_and_writes_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Downloader should take a URL and create an mp4, mp3 plus manifest.json."""

    monkeypatch.chdir(tmp_path)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_test_downloader"

    session_dir = tmp_path / "sessions" / run_id
    session_dir.mkdir(parents=True, exist_ok=True)

    config_path = session_dir / "session.yaml"
    url = "https://example.com/video"
    _write_session_yaml(config_path, run_id, url)

    # Monkeypatch the internal yt-dlp helper so the test stays offline.
    def fake_download(url_arg: str, target_path: Path) -> None:  # type: ignore[no-redef]
        assert url_arg == url
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(b"dummy video data")

    monkeypatch.setattr(downloader, "_download_with_ytdlp", fake_download)

    # Monkeypatch audio extraction so the test does not require ffmpeg.
    def fake_extract_audio(src: Path, target_path: Path) -> None:  # type: ignore[no-redef]
        assert src.is_file()
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(b"dummy audio data")

    monkeypatch.setattr(downloader, "_extract_audio", fake_extract_audio)

    manifest_path = downloader.download_videos(config_path)

    assert manifest_path.is_file()
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest_data["schema_version"] == 1
    assert manifest_data["session"]["content_name"] == run_id
    assert manifest_data["session"]["topic"] == "Test Topic"
    assert manifest_data["videos"][0]["requested_prompts"] == []

    entry = manifest_data["videos"][0]
    output_path = Path(entry["output_path"])
    assert output_path.is_file()
    assert output_path.read_bytes() == b"dummy video data"

    audio_path = Path(entry["audio_path"])
    assert audio_path.is_file()
    assert audio_path.read_bytes() == b"dummy audio data"


def test_download_videos_download_only_skips_audio_extraction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_test_download_only"
    session_dir = tmp_path / "sessions" / run_id
    session_dir.mkdir(parents=True, exist_ok=True)

    config_path = session_dir / "session.yaml"
    url = "https://example.com/reference-video"
    _write_session_yaml(config_path, run_id, url, download_only=True)

    def fake_download(url_arg: str, target_path: Path) -> None:
        assert url_arg == url
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(b"dummy video data")

    monkeypatch.setattr(downloader, "_download_with_ytdlp", fake_download)

    def fail_extract_audio(_src: Path, _target_path: Path) -> None:
        raise AssertionError("_extract_audio should not be called for download-only videos")

    monkeypatch.setattr(downloader, "_extract_audio", fail_extract_audio)

    manifest_path = downloader.download_videos(config_path)
    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = manifest_data["videos"][0]

    assert entry["download_only"] is True
    assert entry["audio_path"] is None
    assert entry["requested_prompts"] == []

    output_path = Path(entry["output_path"])
    assert output_path.is_file()
    assert output_path.read_bytes() == b"dummy video data"

    expected_audio = output_path.with_name(f"{run_id}_index_1_audio.mp3")
    assert not expected_audio.exists()


def test_extract_audio_failure_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A partial MP3 must not remain, or the next run would treat it as complete."""

    def fake_run(cmd: list[str], check: bool) -> SimpleNamespace:
        Path(cmd[-1]).write_bytes(b"partial audio")
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(downloader.subprocess, "run", fake_run)

    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        downloader._extract_audio(tmp_path / "video.mp4", tmp_path / "audio.mp3")

    assert list(tmp_path.iterdir()) == []
