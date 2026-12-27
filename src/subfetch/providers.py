"""Online subtitle providers and IMDb metadata resolution."""

from __future__ import annotations

import logging
import re
import threading
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
from babelfish import Language
from dogpile.cache.exception import RegionAlreadyConfigured
from subliminal.cache import region as subliminal_region
from subliminal.providers.bsplayer import BSPlayerProvider
from subliminal.providers.gestdown import GestdownProvider
from subliminal.providers.podnapisi import PodnapisiProvider
from subliminal.providers.subtis import SubtisProvider
from subliminal.video import Episode, Movie, Video

from subfetch.config import language_display_name, normalize_lang_code, to_alpha3, to_babelfish_language
from subfetch.models import AppConfig, MediaFile, SubtitleCandidate
from subfetch.subtitles import extract_subtitle_from_zip, score_candidate

logger = logging.getLogger(__name__)

_IMDB_RE = re.compile(r"(tt\d{7,9})", re.IGNORECASE)
_CLEAN_RE = re.compile(r"[^a-z0-9]+")
_REGION_LOCK = threading.Lock()
_REGION_READY = False

PROVIDER_METADATA: dict[str, dict[str, str]] = {
    "opensubtitles_v3": {
        "label": "OpenSubtitles v3 (No Key)",
        "description": "Free keyless hash & IMDb search across 20+ languages (movies & TV).",
    },
    "bsplayer": {
        "label": "BSPlayer Hash Search (No Key)",
        "description": "Free keyless exact file-hash search for local video files.",
    },
    "gestdown": {
        "label": "Gestdown (No Key)",
        "description": "Free keyless Addic7ed-backed TV episode subtitles.",
    },
    "podnapisi": {
        "label": "Podnapisi (No Key)",
        "description": "Free keyless movies & TV subtitles (when podnapisi.net is reachable).",
    },
    "subtis": {
        "label": "Subtis (No Key, ES)",
        "description": "Free keyless Spanish movie subtitles.",
    },
    "opensubtitlescom": {
        "label": "OpenSubtitles.com REST API",
        "description": "Official OpenSubtitles.com API (requires free API key & login in Settings).",
    },
    "subdl": {
        "label": "SubDL API",
        "description": "Official SubDL API v1 (requires free API key in Settings).",
    },
}


def ensure_subliminal_cache() -> None:
    """Configure subliminal's dogpile cache region once per process."""
    global _REGION_READY
    if _REGION_READY:
        return
    with _REGION_LOCK:
        if _REGION_READY:
            return
        try:
            subliminal_region.configure("dogpile.cache.memory")
        except RegionAlreadyConfigured:
            pass
        _REGION_READY = True


def _norm(text: str | None) -> str:
    return _CLEAN_RE.sub("", (text or "").lower())


def _extract_imdb_from_local(media: MediaFile) -> str | None:
    """Look for an IMDb ID in the filename or sibling .nfo file."""
    match = _IMDB_RE.search(media.path.name)
    if match:
        return match.group(1).lower()
    parent = media.path.parent
    if parent.exists():
        nfo_candidates = [media.path.with_suffix(".nfo"), *list(parent.glob("*.nfo"))[:3]]
        for nfo in nfo_candidates:
            if nfo.is_file():
                try:
                    content = nfo.read_text(encoding="utf-8", errors="ignore")[:8192]
                except OSError:
                    continue
                m = _IMDB_RE.search(content)
                if m:
                    return m.group(1).lower()
    return None


class ImdbResolver:
    """Resolves IMDb IDs via local hints or Stremio's Cinemeta catalog API."""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str, int | None], str | None] = {}
        self._lock = threading.Lock()
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "SubFetch/0.1"

    def resolve(self, media: MediaFile, title_override: str | None = None) -> str | None:
        local_id = _extract_imdb_from_local(media) if not title_override else None
        if local_id:
            return local_id

        query_title = (title_override or media.title or "").strip()
        if not query_title:
            return None

        catalog_type = "series" if media.media_type == "episode" else "movie"
        cache_key = (catalog_type, query_title.lower(), media.year)
        with self._lock:
            if cache_key in self._cache:
                return self._cache[cache_key]

        imdb_id: str | None = None
        try:
            url = f"https://v3-cinemeta.strem.io/catalog/{catalog_type}/top/search={quote(query_title)}.json"
            resp = self._session.get(url, timeout=8)
            if resp.ok:
                metas = resp.json().get("metas") or []
                imdb_id = self._pick_best_meta(metas, query_title, media.year)
        except Exception as exc:
            logger.debug("Cinemeta lookup failed for %r: %s", query_title, exc)

        with self._lock:
            self._cache[cache_key] = imdb_id
        return imdb_id

    @staticmethod
    def _pick_best_meta(metas: list[dict[str, Any]], query_title: str, year: int | None) -> str | None:
        if not metas:
            return None
        target = _norm(query_title)
        best_id: str | None = None
        best_rank = (-1, -1)

        for idx, meta in enumerate(metas):
            cand_id = str(meta.get("id") or "")
            if not cand_id.startswith("tt"):
                continue
            cand_name = _norm(str(meta.get("name") or ""))
            title_score = 3 if cand_name == target else (2 if target in cand_name or cand_name in target else 0)

            year_score = 0
            release_info = str(meta.get("releaseInfo") or "")
            year_match = re.search(r"(\d{4})", release_info)
            if year and year_match:
                cand_year = int(year_match.group(1))
                if cand_year == year:
                    year_score = 3
                elif abs(cand_year - year) == 1:
                    year_score = 1
                else:
                    year_score = -2

            rank = (title_score + year_score, -idx)
            if rank > best_rank:
                best_rank = rank
                best_id = cand_id

        return best_id or str(metas[0].get("id") or "") or None


def build_subliminal_video(media: MediaFile, title_override: str | None = None) -> Video:
    """Construct a subliminal Movie or Episode object from a MediaFile."""
    hashes = (
        {
            "opensubtitles": media.movie_hash,
            "opensubtitlescom": media.movie_hash,
            "bsplayer": media.movie_hash,
        }
        if media.movie_hash
        else {}
    )
    effective_title = (title_override or media.title or media.path.stem).strip()
    if media.media_type == "episode" and media.season is not None and media.episode is not None:
        return Episode(
            name=str(media.path),
            series=effective_title,
            season=media.season,
            episodes=media.episode,
            year=media.year,
            title=media.episode_title,
            source=media.source,
            release_group=media.release_group,
            resolution=media.resolution,
            video_codec=media.video_codec,
            size=media.file_size,
            hashes=hashes,
        )
    return Movie(
        name=str(media.path),
        title=effective_title,
        year=media.year,
        source=media.source,
        release_group=media.release_group,
        resolution=media.resolution,
        video_codec=media.video_codec,
        size=media.file_size,
        hashes=hashes,
    )


class BaseSubtitleProvider(ABC):
    """Interface for all subtitle providers."""

    name: str
    requires_api_key: bool = False
    supports_movie: bool = True
    supports_episode: bool = True

    def is_configured(self, config: AppConfig) -> bool:
        return True

    def supports_media(self, media: MediaFile) -> bool:
        if media.media_type == "episode":
            return self.supports_episode and media.season is not None and media.episode is not None
        return self.supports_movie

    @abstractmethod
    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        """Return scored candidates for the media file."""

    @abstractmethod
    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        """Download raw subtitle bytes for a candidate."""


class OpenSubtitlesV3Provider(BaseSubtitleProvider):
    """Keyless OpenSubtitles v3 addon endpoint (supports hash + IMDb across 20+ languages)."""

    name = "opensubtitles_v3"
    base_url = "https://opensubtitles-v3.strem.io"

    def __init__(self) -> None:
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "SubFetch/0.1"

    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        if not imdb_id:
            return []

        if media.media_type == "episode" and media.season is not None and media.episode is not None:
            resource_type = "series"
            resource_id = f"{imdb_id}:{media.season}:{media.episode}"
        else:
            resource_type = "movie"
            resource_id = imdb_id

        extra = ""
        if media.movie_hash and media.file_size and not query_override:
            extra = f"/videoHash={media.movie_hash}&videoSize={media.file_size}"

        url = f"{self.base_url}/subtitles/{resource_type}/{resource_id}{extra}.json"
        resp = self._session.get(url, timeout=12)
        resp.raise_for_status()
        items = resp.json().get("subtitles") or []

        wanted_alpha3 = {to_alpha3(lang) for lang in languages}
        wanted_alpha1 = {normalize_lang_code(lang) for lang in languages}
        results: list[SubtitleCandidate] = []

        for idx, item in enumerate(items):
            raw_lang = str(item.get("lang") or "eng").lower()
            norm_lang = normalize_lang_code(raw_lang)
            if raw_lang not in wanted_alpha3 and norm_lang not in wanted_alpha1:
                continue

            dl_url = str(item.get("url") or "").strip()
            if not dl_url:
                continue

            sub_file = str(item.get("subtitleFileName") or "")
            rel_name = str(item.get("movieReleaseName") or sub_file or f"OpenSubtitles-{item.get('id', idx)}")
            if sub_file and sub_file not in rel_name:
                display_rel = f"{rel_name} ({sub_file})"
            else:
                display_rel = rel_name

            fps_milli = item.get("fpsMilli")
            fps = round(float(fps_milli) / 1000.0, 3) if fps_milli else None
            hash_matched = str(item.get("m") or "").lower() == "h"

            cand = SubtitleCandidate(
                id=f"osv3:{item.get('id', idx)}",
                provider=self.name,
                language=norm_lang,
                language_name=language_display_name(norm_lang),
                release_name=display_rel,
                file_name=sub_file or f"{rel_name}.srt",
                hash_matched=hash_matched,
                hearing_impaired=("sdh" in display_rel.lower() or ".hi." in display_rel.lower()),
                fps=fps,
                payload={"url": dl_url},
                detected_encoding=str(item.get("SubEncoding") or "UTF-8"),
            )
            hints = {
                "imdb_match": True,
                "release_group": item.get("releaseGroup"),
                "source": item.get("releaseFormat"),
                "season": item.get("season") or media.season,
                "episode": item.get("episode") or media.episode,
            }
            score_candidate(media, cand, config, meta_hints=hints)
            results.append(cand)

        return results

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        url = str((candidate.payload or {}).get("url") or "")
        if not url:
            raise ValueError("Missing download URL for OpenSubtitles v3 candidate.")
        resp = self._session.get(url, timeout=15)
        resp.raise_for_status()
        if not resp.content:
            raise RuntimeError("Provider returned an empty subtitle file.")
        return resp.content


class SubDLProvider(BaseSubtitleProvider):
    """Official SubDL REST API v1 provider."""

    name = "subdl"
    requires_api_key = True
    search_url = "https://api.subdl.com/api/v1/subtitles"
    download_host = "https://dl.subdl.com"

    def __init__(self) -> None:
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "SubFetch/0.1"

    def is_configured(self, config: AppConfig) -> bool:
        return bool(config.subdl_api_key.strip())

    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        api_key = config.subdl_api_key.strip()
        if not api_key:
            return []

        lang_codes = ",".join(
            sorted({normalize_lang_code(l).split("-")[0].upper() for l in languages if l})
        )
        params: dict[str, Any] = {
            "api_key": api_key,
            "languages": lang_codes or "EN",
            "subs_per_page": 30,
        }
        if media.media_type == "episode":
            params["type"] = "tv"
            if media.season is not None:
                params["season_number"] = media.season
            if media.episode is not None:
                params["episode_number"] = media.episode
        else:
            params["type"] = "movie"
            if media.year:
                params["year"] = media.year

        if imdb_id and not query_override:
            params["imdb_id"] = imdb_id
        else:
            params["film_name"] = (query_override or media.title or media.path.stem).strip()

        resp = self._session.get(self.search_url, params=params, timeout=12)
        resp.raise_for_status()
        data = resp.json()
        if not data.get("status"):
            return []

        subtitles = data.get("subtitles") or []
        results: list[SubtitleCandidate] = []
        for idx, sub in enumerate(subtitles):
            rel_url = str(sub.get("url") or "").strip()
            if not rel_url:
                continue
            raw_lang = str(sub.get("lang") or "EN").lower()
            norm_lang = normalize_lang_code(raw_lang)
            release_name = str(sub.get("release_name") or sub.get("name") or f"SubDL-{idx}")
            full_url = rel_url if rel_url.startswith("http") else f"{self.download_host}{rel_url}"
            cand = SubtitleCandidate(
                id=f"subdl:{idx}:{rel_url}",
                provider=self.name,
                language=norm_lang,
                language_name=language_display_name(norm_lang),
                release_name=release_name,
                file_name=str(sub.get("name") or f"{release_name}.srt"),
                hearing_impaired=bool(sub.get("hi", False)),
                fps=float(sub["fps"]) if sub.get("fps") else None,
                rating=float(sub["rating"]) if sub.get("rating") else None,
                payload={"url": full_url, "preferred_stem": media.path.stem},
            )
            score_candidate(media, cand, config, meta_hints={"imdb_match": bool(imdb_id)})
            results.append(cand)
        return results

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        payload = candidate.payload or {}
        url = str(payload.get("url") or "")
        if not url:
            raise ValueError("Missing SubDL download URL.")
        headers = {"x-api-key": config.subdl_api_key.strip()} if config.subdl_api_key.strip() else {}
        resp = self._session.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        if url.lower().endswith(".zip") or resp.content[:2] == b"PK":
            content, _ = extract_subtitle_from_zip(resp.content, str(payload.get("preferred_stem") or ""))
            return content
        return resp.content


class OpenSubtitlesComRestProvider(BaseSubtitleProvider):
    """Official OpenSubtitles.com REST API v1 provider (requires API key & credentials)."""

    name = "opensubtitlescom"
    requires_api_key = True
    base_url = "https://api.opensubtitles.com/api/v1"

    def __init__(self) -> None:
        self._session = requests.Session()
        self._token: str | None = None
        self._lock = threading.Lock()

    def is_configured(self, config: AppConfig) -> bool:
        return bool(
            config.opensubtitles_api_key.strip()
            and config.opensubtitles_username.strip()
            and config.opensubtitles_password
        )

    def _headers(self, config: AppConfig) -> dict[str, str]:
        headers = {
            "Api-Key": config.opensubtitles_api_key.strip(),
            "User-Agent": "SubFetch v0.1",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _ensure_login(self, config: AppConfig) -> None:
        with self._lock:
            if self._token:
                return
            resp = self._session.post(
                f"{self.base_url}/login",
                json={
                    "username": config.opensubtitles_username.strip(),
                    "password": config.opensubtitles_password,
                },
                headers=self._headers(config),
                timeout=12,
            )
            resp.raise_for_status()
            token = resp.json().get("token")
            if not token:
                raise RuntimeError("OpenSubtitles.com login succeeded without returning a token.")
            self._token = str(token)

    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        if not self.is_configured(config):
            return []

        lang_str = ",".join(sorted({normalize_lang_code(l).lower() for l in languages if l}))
        params: dict[str, Any] = {
            "languages": lang_str or "en",
            "order_by": "download_count",
            "order_direction": "desc",
        }
        if media.movie_hash and not query_override:
            params["moviehash"] = media.movie_hash
        if query_override:
            params["query"] = query_override.strip()
        else:
            params["query"] = (media.title or media.path.stem).strip()
        if media.media_type == "episode":
            params["type"] = "episode"
            if media.season is not None:
                params["season_number"] = media.season
            if media.episode is not None:
                params["episode_number"] = media.episode
        else:
            params["type"] = "movie"
            if media.year:
                params["year"] = media.year
        if imdb_id and not query_override:
            params["imdb_id"] = imdb_id.lstrip("t")

        # Sort query parameters alphabetically for OpenSubtitles CDN rule
        sorted_params = dict(sorted(params.items()))
        resp = self._session.get(
            f"{self.base_url}/subtitles",
            params=sorted_params,
            headers=self._headers(config),
            timeout=12,
        )
        resp.raise_for_status()
        items = resp.json().get("data") or []

        results: list[SubtitleCandidate] = []
        for item in items:
            attrs = item.get("attributes") or {}
            files = attrs.get("files") or []
            if not files:
                continue
            file_info = files[0]
            file_id = file_info.get("file_id")
            if not file_id:
                continue

            norm_lang = normalize_lang_code(str(attrs.get("language") or "en"))
            release = str(attrs.get("release") or file_info.get("file_name") or f"OS-{item.get('id')}")
            feature = attrs.get("feature_details") or {}
            cand = SubtitleCandidate(
                id=f"oscom:{item.get('id')}",
                provider=self.name,
                language=norm_lang,
                language_name=language_display_name(norm_lang),
                release_name=release,
                file_name=str(file_info.get("file_name") or f"{release}.srt"),
                hash_matched=bool(attrs.get("moviehash_match", False)),
                hearing_impaired=bool(attrs.get("hearing_impaired", False)),
                forced=bool(attrs.get("foreign_parts_only", False)),
                fps=float(attrs["fps"]) if attrs.get("fps") else None,
                download_count=int(attrs["download_count"]) if attrs.get("download_count") is not None else None,
                page_link=str(attrs.get("url") or "") or None,
                payload={"file_id": int(file_id), "file_name": str(file_info.get("file_name") or "")},
            )
            hints = {
                "title": feature.get("parent_title") or feature.get("title"),
                "year": feature.get("year"),
                "season": feature.get("season_number"),
                "episode": feature.get("episode_number"),
                "imdb_match": bool(imdb_id),
            }
            score_candidate(media, cand, config, meta_hints=hints)
            results.append(cand)
        return results

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        self._ensure_login(config)
        payload = candidate.payload or {}
        body = {
            "file_id": payload["file_id"],
            "file_name": payload.get("file_name") or "subtitle.srt",
            "sub_format": "srt",
        }
        resp = self._session.post(
            f"{self.base_url}/download",
            json=body,
            headers=self._headers(config),
            timeout=15,
        )
        if resp.status_code == 401:
            # Token expired; re-login once
            with self._lock:
                self._token = None
            self._ensure_login(config)
            resp = self._session.post(
                f"{self.base_url}/download",
                json=body,
                headers=self._headers(config),
                timeout=15,
            )
        resp.raise_for_status()
        link = resp.json().get("link")
        if not link:
            raise RuntimeError("OpenSubtitles.com did not return a download link.")
        dl = self._session.get(link, timeout=15)
        dl.raise_for_status()
        return dl.content


class SubliminalProviderAdapter(BaseSubtitleProvider):
    """Adapter wrapping a keyless subliminal Provider subclass."""

    def __init__(
        self,
        name: str,
        provider_cls: type,
        *,
        supports_movie: bool = True,
        supports_episode: bool = True,
        requires_hash: bool = False,
        only_languages: set[str] | None = None,
    ) -> None:
        self.name = name
        self._provider_cls = provider_cls
        self.supports_movie = supports_movie
        self.supports_episode = supports_episode
        self._requires_hash = requires_hash
        self._only_languages = only_languages

    def supports_media(self, media: MediaFile) -> bool:
        if self._requires_hash and not (media.movie_hash and media.file_size):
            return False
        return super().supports_media(media)

    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        ensure_subliminal_cache()
        if self._only_languages:
            filtered = [l for l in languages if normalize_lang_code(l) in self._only_languages]
            if not filtered:
                return []
            lang_objs: set[Language] = {to_babelfish_language(l) for l in filtered}
        else:
            lang_objs = {to_babelfish_language(l) for l in languages}

        video = build_subliminal_video(media, title_override=query_override)
        with self._provider_cls() as provider:
            subs = provider.list_subtitles(video, lang_objs)

        results: list[SubtitleCandidate] = []
        for idx, sub in enumerate(subs):
            norm_lang = normalize_lang_code(sub.language.alpha2 or str(sub.language))
            release_info = str(getattr(sub, "info", "") or getattr(sub, "id", "") or f"{self.name}-{idx}").strip()
            matches = sub.get_matches(video)
            cand = SubtitleCandidate(
                id=f"{self.name}:{sub.id}:{idx}",
                provider=self.name,
                language=norm_lang,
                language_name=language_display_name(norm_lang),
                release_name=release_info,
                file_name=f"{release_info}.srt",
                hash_matched="hash" in matches,
                hearing_impaired=bool(getattr(sub, "hearing_impaired", False)),
                fps=getattr(sub, "fps", None),
                page_link=getattr(sub, "page_link", None),
                payload={"subliminal_sub": sub},
            )
            score_candidate(media, cand, config)
            # Incorporate subliminal's own match signals if ours were sparse
            if "hash" in matches and not cand.hash_matched:
                cand.hash_matched = True
            results.append(cand)
        return results

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        ensure_subliminal_cache()
        sub = (candidate.payload or {}).get("subliminal_sub")
        if sub is None:
            raise ValueError(f"Missing subliminal subtitle handle for {candidate.id}")
        with self._provider_cls() as provider:
            provider.download_subtitle(sub)
        if not sub.content:
            raise RuntimeError(f"Provider '{self.name}' returned empty subtitle content.")
        return bytes(sub.content)


def build_provider_registry() -> dict[str, BaseSubtitleProvider]:
    """Instantiate all supported subtitle providers."""
    return {
        "opensubtitles_v3": OpenSubtitlesV3Provider(),
        "bsplayer": SubliminalProviderAdapter(
            "bsplayer", BSPlayerProvider, supports_movie=True, supports_episode=True, requires_hash=True
        ),
        "gestdown": SubliminalProviderAdapter(
            "gestdown", GestdownProvider, supports_movie=False, supports_episode=True
        ),
        "podnapisi": SubliminalProviderAdapter(
            "podnapisi", PodnapisiProvider, supports_movie=True, supports_episode=True
        ),
        "subtis": SubliminalProviderAdapter(
            "subtis", SubtisProvider, supports_movie=True, supports_episode=False, only_languages={"es"}
        ),
        "opensubtitlescom": OpenSubtitlesComRestProvider(),
        "subdl": SubDLProvider(),
    }
