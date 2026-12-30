"""Domain models for SubFetch."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class EmbeddedTrack:
    """Represents a subtitle stream embedded inside a media container."""

    stream_index: int
    subtitle_index: int
    codec_name: str
    language: str = "und"
    title: str = ""
    is_default: bool = False
    is_forced: bool = False
    is_text_based: bool = True
    target_extension: str = ".srt"

    @property
    def display_label(self) -> str:
        parts = [f"#{self.subtitle_index + 1} (stream {self.stream_index})"]
        parts.append(self.language.upper() if self.language else "UND")
        if self.title:
            parts.append(f'"{self.title}"')
        parts.append(f"[{self.codec_name}]")
        if self.is_forced:
            parts.append("FORCED")
        if self.is_default:
            parts.append("DEFAULT")
        if not self.is_text_based:
            parts.append("(bitmap)")
        return " ".join(parts)


@dataclass(slots=True)
class MediaFile:
    """Represents a scanned video file with parsed metadata and hash."""

    path: Path
    file_size: int
    movie_hash: str | None = None
    duration_seconds: float | None = None
    media_type: str = "unknown"  # "movie" | "episode" | "unknown"
    title: str = ""
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    episode_title: str | None = None
    release_group: str | None = None
    resolution: str | None = None
    source: str | None = None
    video_codec: str | None = None
    existing_subtitles: list[Path] = field(default_factory=list)
    embedded_tracks: list[EmbeddedTrack] = field(default_factory=list)
    guessit_raw: dict[str, Any] = field(default_factory=dict)

    @property
    def display_title(self) -> str:
        base = self.title or self.path.stem
        if self.media_type == "episode" and self.season is not None and self.episode is not None:
            return f"{base} S{self.season:02d}E{self.episode:02d}"
        if self.year:
            return f"{base} ({self.year})"
        return base

    @property
    def has_subtitles(self) -> bool:
        return bool(self.existing_subtitles)


@dataclass(slots=True)
class SubtitleCandidate:
    """Represents a candidate subtitle found from an online provider."""

    id: str
    provider: str
    language: str
    language_name: str
    release_name: str
    file_name: str = ""
    score: int = 0
    confidence_pct: int = 0
    hash_matched: bool = False
    hearing_impaired: bool = False
    forced: bool = False
    fps: float | None = None
    download_count: int | None = None
    rating: float | None = None
    matches: list[str] = field(default_factory=list)
    page_link: str | None = None
    payload: Any = field(default=None, repr=False)
    cached_content: bytes | None = field(default=None, repr=False)
    detected_encoding: str | None = None

    @property
    def summary_flags(self) -> str:
        flags: list[str] = []
        if self.hash_matched:
            flags.append("HASH")
        if self.hearing_impaired:
            flags.append("HI/SDH")
        if self.forced:
            flags.append("FORCED")
        if self.fps:
            flags.append(f"{self.fps:g}fps")
        return " · ".join(flags)


@dataclass(slots=True)
class DownloadResult:
    """Outcome of downloading or extracting a subtitle for a media file."""

    media_path: Path
    subtitle_path: Path | None
    success: bool
    source_kind: str  # "online" | "embedded" | "skipped" | "error"
    provider: str | None = None
    language: str | None = None
    message: str = ""
    saved_paths: list[Path] = field(default_factory=list)


@dataclass(slots=True)
class AppConfig:
    """Persistent application configuration."""

    languages: list[str] = field(default_factory=lambda: ["en"])
    naming_mode: str = "video_lang"  # "video_lang" (movie.en.srt) | "video_only" (movie.srt)
    skip_existing: bool = True
    backup_existing: bool = True
    download_all_languages: bool = False
    hearing_impaired: str = "include"  # "include" | "exclude" | "only"
    prefer_embedded: bool = False
    enabled_providers: list[str] = field(
        default_factory=lambda: [
            "opensubtitles_v3",
            "bsplayer",
            "gestdown",
            "podnapisi",
            "subtis",
            "opensubtitlescom",
            "subdl",
        ]
    )
    opensubtitles_api_key: str = ""
    opensubtitles_username: str = ""
    opensubtitles_password: str = ""
    subdl_api_key: str = ""
