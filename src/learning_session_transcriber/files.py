"""File helpers shared by the pipeline steps."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def atomic_output(path: Path) -> Iterator[Path]:
    """Yield a temporary sibling path and rename it to ``path`` on success.

    Steps skip work when their output exists, so an interrupted write must never
    leave a file under the final name. The suffix is kept because ffmpeg uses it
    to choose the output format.
    """
    partial = path.with_name(f"{path.stem}.partial{path.suffix}")
    try:
        yield partial
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
