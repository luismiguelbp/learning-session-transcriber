"""Session configuration models and loader.

A *session* represents one logical set of videos and optional configuration.
Users create one YAML configuration file per session, typically placed under
``sessions/<content_name>/session.yaml``
where ``content_name`` follows the pattern::

    YYYYMMDD_HHmmss_session-topic

See ``session.example.yaml`` for a complete example.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .config import DEFAULT_OPENAI_MODEL


@dataclass
class VideoConfig:
    """Configuration for a single video in a session."""

    index: int
    title: str
    url: Optional[str] = None
    local_path: Optional[str] = None
    download_only: bool = False
    # Optional list of per-video postprocess prompt names defined in
    # prompts.yaml under the ``per_video`` section.
    postprocess_prompts: Optional[List[str]] = None

    def slug(self) -> str:
        """Return a filesystem‑friendly slug based on the title."""
        base = self.title.strip().lower().replace(" ", "-")
        safe = "".join(ch for ch in base if ch.isalnum() or ch in ("-", "_"))
        return safe or f"video-{self.index}"


@dataclass
class PdfConfig:
    """Configuration for the related PDF."""

    title: str
    path: str  # path relative to the session folder


@dataclass
class SessionConfig:
    """Top‑level session configuration.

    All generated artifacts for a session live directly under
    ``outputs/<content_name>/`` in a flattened layout. Helper properties
    that mention specific subdirectories (videos, transcripts, pdf, prompts)
    currently all resolve to this root folder. Paths in ``include_resources``
    are relative to the session directory (same as ``pdf.path``).
    """

    content_name: str
    topic: str
    videos: List[VideoConfig]
    # PDF is optional so that users can run steps that only need videos,
    # such as the downloader, without configuring a PDF up front.
    pdf: Optional[PdfConfig] = None
    language: str = "es"
    llm_model: str = DEFAULT_OPENAI_MODEL
    # Optional list of main-document postprocess prompt names defined in
    # prompts.yaml under the ``main_document`` section.
    main_postprocess_prompts: Optional[List[str]] = None
    # Optional path to prompts.yaml file (resolved relative to session directory).
    # If None, the default prompts.yaml will be used.
    prompts_path: Optional[Path] = None
    # Optional mapping of resource key to one or more paths (relative to the
    # session directory). Used by prompts that declare include_resources in
    # prompts.yaml. A YAML string is stored as a one-item list.
    include_resources: Optional[Dict[str, List[str]]] = None

    @property
    def outputs_root(self) -> Path:
        """Root output folder for this session."""
        return Path("outputs") / self.content_name

    @property
    def videos_output_dir(self) -> Path:
        # Flattened layout: keep everything under outputs_root.
        return self.outputs_root

    @property
    def transcripts_output_dir(self) -> Path:
        # Flattened layout: keep everything under outputs_root.
        return self.outputs_root

    @property
    def pdf_output_dir(self) -> Path:
        # Flattened layout: keep everything under outputs_root.
        return self.outputs_root

    @property
    def prompts_output_dir(self) -> Path:
        # Flattened layout: keep everything under outputs_root.
        return self.outputs_root

    @property
    def main_markdown_path(self) -> Path:
        return self.outputs_root / f"{self.content_name}_main.md"

    # --- Helpers for post-processing configuration ---

    def get_video_postprocess_prompts(self, index: int) -> List[str]:
        """Return the list of postprocess prompt names for a given video index."""

        for video in self.videos:
            if video.index == index and video.postprocess_prompts:
                return video.postprocess_prompts
        return []

    def get_main_postprocess_prompts(self) -> List[str]:
        """Return the list of postprocess prompt names for the main document."""

        return self.main_postprocess_prompts or []


def _require_output_name(value: str) -> str:
    """Keep content_name as one path segment so outputs stay under outputs/."""
    name = value.strip()
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or "\x00" in name
    ):
        raise ValueError("content_name must be a single path segment without separators")
    return name


def _resolve_within_session(session_dir: Path, relative: str, label: str) -> Path:
    """Resolve a session-relative path and reject escapes outside that directory."""
    if "\x00" in relative or relative.startswith(("/", "\\")):
        raise ValueError(f"{label} must be a path inside the session directory")
    root = session_dir.resolve()
    resolved = (root / relative).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(f"{label} must stay inside the session directory")
    return resolved


def _include_resource_paths(key: str, value: object) -> List[str]:
    """Normalize one include_resources value to a list of paths."""
    if isinstance(value, str):
        path = value.strip()
        return [path] if path else []
    if isinstance(value, list):
        paths: List[str] = []
        for item in value:
            if not isinstance(item, str):
                raise ValueError(
                    f"include_resources key {key!r} must be a path or a list of paths; "
                    f"got item {item!r}"
                )
            path = item.strip()
            if path:
                paths.append(path)
        return paths
    raise ValueError(
        f"include_resources key {key!r} must be a path or a list of paths; got {value!r}"
    )


def _validate_include_resource_file(key: str, path_str: str, session_dir: Path) -> None:
    """Validate that an include_resources path resolves to a readable file."""
    resolved_path = _resolve_within_session(
        session_dir, path_str, f"include_resources key {key!r}"
    )
    if not resolved_path.exists():
        raise ValueError(
            f"include_resources key {key!r} points to missing file: {path_str!r} "
            f"(resolved to {resolved_path})"
        )
    if not resolved_path.is_file():
        raise ValueError(
            f"include_resources key {key!r} must point to a file: {path_str!r} "
            f"(resolved to {resolved_path})"
        )
    try:
        # Open in binary mode to validate readability for both text and binary assets.
        with resolved_path.open("rb"):
            pass
    except OSError as exc:  # pragma: no cover - platform-dependent file permission failures
        raise ValueError(
            f"include_resources key {key!r} points to unreadable file: {path_str!r} "
            f"(resolved to {resolved_path})"
        ) from exc


def _parse_download_only(value: object, *, video_index: int) -> bool:
    """Parse download_only from YAML with explicit, safe coercion."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "1", "yes"}:
            return True
        if lowered in {"false", "0", "no", ""}:
            return False
    raise ValueError(
        f"Video {video_index} has invalid 'download_only' value: {value!r}. "
        "Expected a boolean."
    )


def _validate_and_build(raw: dict, config_path: Path) -> SessionConfig:
    """Validate a raw dict from YAML and build a SessionConfig.
    
    Args:
        raw: Parsed YAML content as a dictionary.
        config_path: Path to the session.yaml file (used to resolve relative paths).
    """

    if "content_name" not in raw or "topic" not in raw:
        raise ValueError("Session configuration must contain 'content_name' and 'topic'")

    if "videos" not in raw or not isinstance(raw["videos"], list) or not raw["videos"]:
        raise ValueError("Session configuration must contain a non‑empty 'videos' list")

    videos: List[VideoConfig] = []
    seen_indices: set[int] = set()
    for item in raw["videos"]:
        try:
            index = int(item["index"])
        except Exception as exc:  # pragma: no cover - defensive
            raise ValueError(f"Invalid video index in {item!r}") from exc

        if index in seen_indices:
            raise ValueError(f"Duplicate video index {index} in videos list")
        seen_indices.add(index)

        # Title is optional; if empty, downstream code will fall back to a
        # generic slug based on the video index.
        title = str(item.get("title") or "").strip()

        url = item.get("url")
        local_path = item.get("local_path")
        if not url and not local_path:
            raise ValueError(
                f"Video {index} must define at least one of 'url' or 'local_path'"
            )

        raw_pp = item.get("postprocess_prompts", item.get("postprocess_prompt"))
        if isinstance(raw_pp, list):
            postprocess_prompts = [str(name) for name in raw_pp if str(name).strip()]
        elif raw_pp:
            postprocess_prompts = [str(raw_pp)]
        else:
            postprocess_prompts = None

        download_only = _parse_download_only(
            item.get("download_only"),
            video_index=index,
        )
        if download_only and postprocess_prompts:
            raise ValueError(
                f"Video {index} cannot define postprocess prompts when "
                "'download_only' is true"
            )

        videos.append(
            VideoConfig(
                index=index,
                title=title,
                url=str(url) if url else None,
                local_path=str(local_path) if local_path else None,
                download_only=download_only,
                postprocess_prompts=postprocess_prompts,
            )
        )

    # Optional PDF configuration.
    pdf_cfg: Optional[PdfConfig] = None
    pdf_raw = raw.get("pdf")
    if isinstance(pdf_raw, dict):
        pdf_title = str(pdf_raw.get("title") or "").strip()
        pdf_path = str(pdf_raw.get("path") or "").strip()
        # Allow empty PDF title; only the path is strictly required when
        # a PDF section is present.
        if not pdf_path:
            raise ValueError("pdf.path is required in session configuration when 'pdf' is defined")
        _resolve_within_session(config_path.parent, pdf_path, "pdf.path")
        pdf_cfg = PdfConfig(title=pdf_title, path=pdf_path)

    language = str(raw.get("language") or "es")
    llm_model = str(raw.get("llm_model") or DEFAULT_OPENAI_MODEL)

    raw_main_pp = raw.get("main_postprocess_prompts", raw.get("main_postprocess_prompt"))
    if isinstance(raw_main_pp, list):
        main_postprocess_prompts = [
            str(name) for name in raw_main_pp if str(name).strip()
        ]
    elif raw_main_pp:
        main_postprocess_prompts = [str(raw_main_pp)]
    else:
        main_postprocess_prompts = None

    # Optional prompts_file: resolve relative to session directory (config_path.parent).
    prompts_path: Optional[Path] = None
    prompts_file = raw.get("prompts_file")
    if prompts_file:
        prompts_file_str = str(prompts_file).strip()
        if prompts_file_str:
            # Resolve relative to the session directory
            prompts_path = _resolve_within_session(
                config_path.parent, prompts_file_str, "prompts_file"
            )

    # Optional include_resources: key -> path or list of paths (session-relative).
    include_resources: Optional[Dict[str, List[str]]] = None
    ir_raw = raw.get("include_resources")
    if isinstance(ir_raw, dict) and ir_raw:
        include_resources = {}
        for key, value in ir_raw.items():
            key_str = str(key)
            paths = _include_resource_paths(key_str, value)
            if not paths:
                continue
            for path_str in paths:
                suffix = Path(path_str).suffix.lower()
                if key_str == "pdf" and suffix != ".pdf":
                    raise ValueError(
                        f"include_resources key 'pdf' must point to a .pdf file; got: {path_str!r}"
                    )
                if key_str == "notes" and suffix != ".txt":
                    raise ValueError(
                        f"include_resources key 'notes' must point to a .txt file; got: {path_str!r}"
                    )
                _validate_include_resource_file(key_str, path_str, config_path.parent)
            include_resources[key_str] = paths
        if not include_resources:
            include_resources = None

    return SessionConfig(
        content_name=_require_output_name(str(raw["content_name"])),
        topic=str(raw["topic"]),
        videos=sorted(videos, key=lambda v: v.index),
        pdf=pdf_cfg,
        language=language,
        llm_model=llm_model,
        main_postprocess_prompts=main_postprocess_prompts,
        prompts_path=prompts_path,
        include_resources=include_resources,
    )


def load_session_config(config_path: Path) -> SessionConfig:
    """Load and validate a session configuration file from disk.

    Supports YAML (``.yaml``, ``.yml``) format.

    ``config_path`` points to the configuration file itself. The caller is responsible
    for keeping track of the *session folder* (``config_path.parent``) when
    resolving relative paths, such as the PDF path.
    
    Args:
        config_path: Path to the session configuration file (YAML).
        
    Returns:
        SessionConfig instance.
        
    Raises:
        ValueError: If file format is unsupported or configuration is invalid.
    """
    suffix = config_path.suffix.lower()
    
    if suffix in (".yaml", ".yml"):
        with config_path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    else:
        raise ValueError(
            f"Unsupported file format: {suffix}. "
            f"Supported formats: .yaml, .yml"
        )

    return _validate_and_build(raw, config_path)
