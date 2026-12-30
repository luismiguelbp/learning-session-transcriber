"""Every documented ``python -m`` command must reach its CLI."""

from __future__ import annotations

import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "module",
    ["", ".run_session", ".downloader", ".transcriber", ".synthesizer", ".extract_pdf", ".prompts"],
)
def test_module_entry_point_shows_help(module: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", f"learning_session_transcriber{module}", "--help"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "--config" in result.stdout
