"""High-level orchestration engine for SubFetch (search, preview, download, extract)."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Iterable

import requests

from subfetch.config import load_config, normalize_lang_code
from subfetch.media import (
    extract_embedded_track,
    find_existing_subtitles,
    resolve_subtitle_output_path,
    scan_media_paths,
)
from subfetch.models import AppConfig, DownloadResult, EmbeddedTrack, MediaFile, SubtitleCandidate
from subfetch.providers import BaseSubtitleProvider, ImdbResolver, build_provider_registry
from subfetch.subtitles import decode_subtitle_bytes, format_subtitle_preview, normalize_to_utf8_bytes

logger = logging.getLogger(__name__)


def _format_provider_error(exc: Exception) -> str:
    if isinstance(exc, requests.exceptions.ConnectTimeout | requests.exceptions.ReadTimeout):
        return "request timed out"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return "server unreachable (network/DNS error)"
    if isinstance(exc, requests.exceptions.HTTPError) and exc.response is not None:
        return f"HTTP {exc.response.status_code}"
    return str(exc)


def _detect_subtitle_extension(text: str, fallback: str = ".srt") -> str:
    head = text.lstrip()[:128]
    if head.startswith("[Script Info]"):
        return ".ass"
    if head.startswith("WEBVTT"):
        return ".vtt"
    return fallback


class SubFetchEngine:
    """Coordinates media scanning, multi-provider subtitle search, preview, download, and extraction."""

    def __init__(
        self,
        config: AppConfig | None = None,
        providers: dict[str, BaseSubtitleProvider] | None = None,
        imdb_resolver: ImdbResolver | None = None,
    ) -> None:
        self.config = config or load_config()
        self.providers = providers or build_provider_registry()
        self.imdb_resolver = imdb_resolver or ImdbResolver()

    def scan(self, inputs: Iterable[Path | str], recursive: bool = True, probe: bool = True) -> list[MediaFile]:
        """Scan files and folders for supported videos."""
        return scan_media_paths(inputs, recursive=recursive, probe=probe)

    def search_subtitles(
        self,
        media: MediaFile,
        languages: list[str] | None = None,
        query_override: str | None = None,
        provider_filter: list[str] | None = None,
    ) -> tuple[list[SubtitleCandidate], list[str]]:
        """Search all active providers concurrently and return (ranked_candidates, warnings)."""
        langs = [normalize_lang_code(l) for l in (languages or self.config.languages) if l]
        if not langs:
            langs = ["en"]

        enabled = set(provider_filter or self.config.enabled_providers)
        active_providers = [
            prov
            for name, prov in self.providers.items()
            if name in enabled and prov.is_configured(self.config) and prov.supports_media(media)
        ]

        if not active_providers:
            return [], ["No active providers are configured for this media type."]

        imdb_id = self.imdb_resolver.resolve(media, title_override=query_override)

        all_candidates: list[SubtitleCandidate] = []
        warnings: list[str] = []

        with ThreadPoolExecutor(max_workers=min(6, len(active_providers))) as pool:
            future_map = {
                pool.submit(
                    prov.search,
                    media,
                    langs,
                    self.config,
                    imdb_id=imdb_id,
                    query_override=query_override,
                ): prov.name
                for prov in active_providers
            }
            for future in as_completed(future_map):
                prov_name = future_map[future]
                try:
                    cands = future.result()
                    all_candidates.extend(cands)
                except Exception as exc:
                    msg = f"{prov_name}: {_format_provider_error(exc)}"
                    logger.debug("Provider search failed (%s)", msg)
                    warnings.append(msg)

        # Apply hearing-impaired strict filter if configured
        if self.config.hearing_impaired == "exclude":
            filtered = [c for c in all_candidates if not c.hearing_impaired]
            if filtered:
                all_candidates = filtered
        elif self.config.hearing_impaired == "only":
            filtered = [c for c in all_candidates if c.hearing_impaired]
            if filtered:
                all_candidates = filtered

        # Deduplicate identical provider + release + language entries
        deduped: list[SubtitleCandidate] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for cand in all_candidates:
            key = (cand.provider, cand.language, cand.release_name.strip().lower())
            if key in seen_keys:
                continue
            seen_keys.add(key)
            deduped.append(cand)

        deduped.sort(
            key=lambda c: (
                1 if c.hash_matched else 0,
                c.score,
                c.download_count or 0,
                1 if c.provider == "opensubtitlescom" else 0,
            ),
            reverse=True,
        )
        return deduped, warnings

    def fetch_candidate_bytes(self, candidate: SubtitleCandidate) -> bytes:
        """Download (or return cached) UTF-8 normalized subtitle bytes for a candidate."""
        if candidate.cached_content is not None:
            return candidate.cached_content

        provider = self.providers.get(candidate.provider)
        if provider is None:
            raise ValueError(f"Unknown provider: {candidate.provider}")

        raw = provider.download(candidate, self.config)
        utf8_bytes, enc = normalize_to_utf8_bytes(raw)
        candidate.cached_content = utf8_bytes
        candidate.detected_encoding = enc
        return utf8_bytes

    def preview_candidate(self, candidate: SubtitleCandidate, max_cues: int = 18) -> str:
        """Download (if needed) and format a preview snippet for a subtitle candidate."""
        content = self.fetch_candidate_bytes(candidate)
        return format_subtitle_preview(content, max_cues=max_cues)

    def download_candidate(
        self,
        media: MediaFile,
        candidate: SubtitleCandidate,
        output_path: Path | None = None,
    ) -> DownloadResult:
        """Download a specific subtitle candidate and save it next to the media file."""
        try:
            content = self.fetch_candidate_bytes(candidate)
            text, _ = decode_subtitle_bytes(content)
            ext = _detect_subtitle_extension(text, fallback=".srt")
            dest = output_path or resolve_subtitle_output_path(
                media.path,
                candidate.language,
                self.config,
                extension=ext,
                forced=candidate.forced,
                hearing_impaired=candidate.hearing_impaired and self.config.naming_mode == "video_lang",
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            media.existing_subtitles = find_existing_subtitles(media.path)
            return DownloadResult(
                media_path=media.path,
                subtitle_path=dest,
                success=True,
                source_kind="online",
                provider=candidate.provider,
                language=candidate.language,
                message=f"Downloaded from {candidate.provider} ({candidate.confidence_pct}% match)",
            )
        except Exception as exc:
            return DownloadResult(
                media_path=media.path,
                subtitle_path=None,
                success=False,
                source_kind="error",
                provider=candidate.provider,
                language=candidate.language,
                message=str(exc),
            )

    def extract_track(
        self,
        media: MediaFile,
        track: EmbeddedTrack,
        output_path: Path | None = None,
        convert_to_srt: bool = True,
    ) -> DownloadResult:
        """Extract an embedded subtitle stream next to the media file."""
        try:
            dest = extract_embedded_track(
                media.path,
                track,
                output_path=output_path,
                config=self.config,
                convert_to_srt=convert_to_srt,
            )
            media.existing_subtitles = find_existing_subtitles(media.path)
            return DownloadResult(
                media_path=media.path,
                subtitle_path=dest,
                success=True,
                source_kind="embedded",
                provider="ffmpeg",
                language=track.language,
                message=f"Extracted embedded track #{track.subtitle_index + 1} ({track.codec_name})",
            )
        except Exception as exc:
            return DownloadResult(
                media_path=media.path,
                subtitle_path=None,
                success=False,
                source_kind="error",
                provider="ffmpeg",
                language=track.language,
                message=str(exc),
            )

    def _pick_best_embedded_track(self, media: MediaFile, languages: list[str]) -> EmbeddedTrack | None:
        text_tracks = [t for t in media.embedded_tracks if t.is_text_based]
        if not text_tracks:
            return None
        wanted = [normalize_lang_code(l) for l in languages]

        def rank(t: EmbeddedTrack) -> tuple[int, int, int]:
            lang_score = 0
            if t.language in wanted:
                lang_score = 100 - wanted.index(t.language)
            elif t.language == "und":
                lang_score = 10
            non_forced = 1 if not t.is_forced else 0
            default_bonus = 1 if t.is_default else 0
            return (lang_score, non_forced, default_bonus)

        best = max(text_tracks, key=rank)
        if best.language not in wanted and best.language != "und":
            return None
        return best

    def auto_process(
        self,
        media: MediaFile,
        languages: list[str] | None = None,
        overwrite: bool = False,
        fallback_to_embedded: bool = True,
    ) -> DownloadResult:
        """Automatically skip existing, download best online match, or extract embedded track."""
        langs = [normalize_lang_code(l) for l in (languages or self.config.languages) if l] or ["en"]

        if self.config.skip_existing and not overwrite and media.has_subtitles:
            existing_names = ", ".join(p.name for p in media.existing_subtitles[:2])
            return DownloadResult(
                media_path=media.path,
                subtitle_path=media.existing_subtitles[0],
                success=True,
                source_kind="skipped",
                message=f"Skipped — already has {existing_names}",
            )

        if self.config.prefer_embedded:
            track = self._pick_best_embedded_track(media, langs)
            if track is not None:
                return self.extract_track(media, track)

        candidates, warnings = self.search_subtitles(media, languages=langs)
        for cand in candidates[:3]:
            res = self.download_candidate(media, cand)
            if res.success:
                return res

        if fallback_to_embedded and not self.config.prefer_embedded:
            track = self._pick_best_embedded_track(media, langs)
            if track is not None:
                res = self.extract_track(media, track)
                if res.success:
                    res.message = f"{res.message} (online fallback)"
                return res

        if not candidates:
            warn_detail = f" ({'; '.join(warnings)})" if warnings else ""
            return DownloadResult(
                media_path=media.path,
                subtitle_path=None,
                success=False,
                source_kind="error",
                message=f"No matching subtitles found{warn_detail}",
            )

        return DownloadResult(
            media_path=media.path,
            subtitle_path=None,
            success=False,
            source_kind="error",
            message="Candidates were found, but downloads failed across top matches.",
        )

    def batch_auto_process(
        self,
        media_files: list[MediaFile],
        languages: list[str] | None = None,
        overwrite: bool = False,
        progress_cb: Callable[[int, int, DownloadResult], None] | None = None,
    ) -> list[DownloadResult]:
        """Process multiple media files sequentially (to respect provider rate limits)."""
        results: list[DownloadResult] = []
        total = len(media_files)
        for idx, media in enumerate(media_files, start=1):
            res = self.auto_process(media, languages=languages, overwrite=overwrite)
            results.append(res)
            if progress_cb is not None:
                progress_cb(idx, total, res)
        return results
