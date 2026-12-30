"""High-level orchestration engine for SubFetch (search, preview, download, extract)."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Iterable

import requests

from subfetch import __version__
from subfetch.config import load_config, normalize_lang_code
from subfetch.media import (
    backup_existing_file,
    extract_embedded_track,
    find_existing_subtitles,
    find_subtitles_for_language,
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
        force_lang_suffix: bool = False,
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
                force_lang_suffix=force_lang_suffix,
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            if self.config.backup_existing:
                backup_existing_file(dest)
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
                saved_paths=[dest],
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

    def _auto_process_multi_lang(
        self,
        media: MediaFile,
        langs: list[str],
        overwrite: bool,
        fallback_to_embedded: bool,
    ) -> DownloadResult:
        missing_langs: list[str] = []
        skipped_langs: list[str] = []
        for lang in langs:
            if self.config.skip_existing and not overwrite and find_subtitles_for_language(media.existing_subtitles, media.path.stem, lang):
                skipped_langs.append(lang)
            else:
                missing_langs.append(lang)

        if not missing_langs:
            return DownloadResult(
                media_path=media.path,
                subtitle_path=media.existing_subtitles[0] if media.existing_subtitles else None,
                success=True,
                source_kind="skipped",
                message=f"Skipped — already has {', '.join(skipped_langs)}",
            )

        saved: list[Path] = []
        done_langs: list[str] = []
        providers_used: list[str] = []
        still_needed: list[str] = list(missing_langs)

        if self.config.prefer_embedded:
            for lang in list(still_needed):
                track = self._pick_best_embedded_track(media, [lang])
                if track is not None:
                    dest_override = resolve_subtitle_output_path(
                        media.path, lang, self.config, extension=".srt" if track.is_text_based else track.target_extension,
                        forced=track.is_forced, force_lang_suffix=len(langs) > 1,
                    )
                    res = self.extract_track(media, track, output_path=dest_override)
                    if res.success and res.subtitle_path:
                        saved.append(res.subtitle_path)
                        done_langs.append(lang)
                        providers_used.append("ffmpeg")
                        still_needed.remove(lang)

        warnings: list[str] = []
        if still_needed:
            candidates, warnings = self.search_subtitles(media, languages=still_needed)
            for lang in list(still_needed):
                lang_cands = [c for c in candidates if c.language == lang]
                for cand in lang_cands[:3]:
                    res = self.download_candidate(media, cand, force_lang_suffix=len(langs) > 1)
                    if res.success and res.subtitle_path:
                        saved.append(res.subtitle_path)
                        done_langs.append(lang)
                        if cand.provider not in providers_used:
                            providers_used.append(cand.provider)
                        still_needed.remove(lang)
                        break

        if still_needed and fallback_to_embedded and not self.config.prefer_embedded:
            for lang in list(still_needed):
                track = self._pick_best_embedded_track(media, [lang])
                if track is not None:
                    dest_override = resolve_subtitle_output_path(
                        media.path, lang, self.config, extension=".srt" if track.is_text_based else track.target_extension,
                        forced=track.is_forced, force_lang_suffix=len(langs) > 1,
                    )
                    res = self.extract_track(media, track, output_path=dest_override)
                    if res.success and res.subtitle_path:
                        saved.append(res.subtitle_path)
                        done_langs.append(lang)
                        if "ffmpeg" not in providers_used:
                            providers_used.append("ffmpeg")
                        still_needed.remove(lang)

        if saved:
            msg_parts = [f"Saved {', '.join(done_langs)}"]
            if skipped_langs:
                msg_parts.append(f"skipped {', '.join(skipped_langs)}")
            if still_needed:
                msg_parts.append(f"missing {', '.join(still_needed)}")
            return DownloadResult(
                media_path=media.path,
                subtitle_path=saved[0],
                success=True,
                source_kind="online" if any(p != "ffmpeg" for p in providers_used) else "embedded",
                provider=", ".join(providers_used),
                language=",".join(done_langs),
                message="; ".join(msg_parts),
                saved_paths=saved,
            )

        warn_detail = f" ({'; '.join(warnings)})" if warnings else ""
        return DownloadResult(
            media_path=media.path,
            subtitle_path=None,
            success=False,
            source_kind="error",
            message=f"No matching subtitles found for {', '.join(missing_langs)}{warn_detail}",
        )

    def auto_process(
        self,
        media: MediaFile,
        languages: list[str] | None = None,
        overwrite: bool = False,
        fallback_to_embedded: bool = True,
        all_languages: bool | None = None,
    ) -> DownloadResult:
        """Automatically skip existing, download best online match, or extract embedded track."""
        langs = [normalize_lang_code(l) for l in (languages or self.config.languages) if l] or ["en"]
        use_all = self.config.download_all_languages if all_languages is None else all_languages
        if use_all and len(langs) > 1:
            return self._auto_process_multi_lang(media, langs, overwrite, fallback_to_embedded)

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


def _parse_semver(tag: str) -> tuple[int, ...]:
    cleaned = tag.strip().lstrip("vV").split("-", 1)[0]
    parts: list[int] = []
    for seg in cleaned.split("."):
        try:
            parts.append(int(seg))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def check_for_updates(
    current_version: str = __version__,
    repo: str = "Kaicho201/SubFetch",
    timeout: int = 8,
) -> dict[str, object]:
    """Query GitHub Releases API for a newer version of SubFetch."""
    resp = requests.get(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"SubFetch/{current_version}"},
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    tag = str(data.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    update_available = bool(latest) and _parse_semver(latest) > _parse_semver(current_version)
    return {
        "current": current_version,
        "latest": latest or current_version,
        "tag": tag or f"v{current_version}",
        "update_available": update_available,
        "url": str(data.get("html_url") or f"https://github.com/{repo}/releases"),
        "name": str(data.get("name") or tag or f"v{current_version}"),
    }
