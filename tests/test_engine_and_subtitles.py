"""Tests for subtitle decoding, scoring, and SubFetchEngine orchestration."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from subfetch.engine import SubFetchEngine
from subfetch.models import AppConfig, EmbeddedTrack, MediaFile, SubtitleCandidate
from subfetch.providers import BaseSubtitleProvider, ImdbResolver
from subfetch.subtitles import (
    decode_subtitle_bytes,
    extract_subtitle_from_zip,
    format_subtitle_preview,
    normalize_to_utf8_bytes,
    score_candidate,
)


class _DummyResolver(ImdbResolver):
    def resolve(self, media: MediaFile, title_override: str | None = None) -> str | None:
        return "tt1375666"


class _FakeProvider(BaseSubtitleProvider):
    def __init__(self, name: str, items: list[SubtitleCandidate] | None = None, fail: bool = False) -> None:
        self.name = name
        self._items = items or []
        self._fail = fail
        self.download_calls = 0

    def search(
        self,
        media: MediaFile,
        languages: list[str],
        config: AppConfig,
        *,
        imdb_id: str | None = None,
        query_override: str | None = None,
    ) -> list[SubtitleCandidate]:
        if self._fail:
            raise RuntimeError("boom")
        return list(self._items)

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        self.download_calls += 1
        return b"1\n00:00:01,000 --> 00:00:03,000\nSample cue line.\n"


def test_decode_and_normalize_cp1252_and_bom() -> None:
    cp1252_bytes = "1\r\n00:00:01,000 --> 00:00:02,000\nCaf\xe9\r\n".encode("cp1252")
    text, _ = decode_subtitle_bytes(cp1252_bytes)
    assert "Café" in text

    utf8_bytes, _ = normalize_to_utf8_bytes(b"\xef\xbb\xbf1\r\n00:00:01,000 --> 00:00:02,000\nHi\r\n")
    assert not utf8_bytes.startswith(b"\xef\xbb\xbf")
    assert b"\r\n" not in utf8_bytes


def test_extract_subtitle_from_zip_prefers_matching_srt() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "info")
        zf.writestr("other.ass", "[Script Info]")
        zf.writestr("Inception.2010.SPARKS.srt", "1\n00:00:01,000 --> 00:00:02,000\nDream\n")

    data, filename = extract_subtitle_from_zip(buf.getvalue(), preferred_stem="SPARKS")
    assert filename == "Inception.2010.SPARKS.srt"
    assert b"Dream" in data


def test_format_subtitle_preview() -> None:
    srt_text = "1\n00:01:05,000 --> 00:01:08,500\nLine one\nLine two\n\n"
    preview = format_subtitle_preview(srt_text)
    assert "[00:01:05 -> 00:01:08]  Line one / Line two" in preview


def test_score_candidate_ranks_hash_and_release_group() -> None:
    cfg = AppConfig()
    media = MediaFile(
        path=Path("Inception.2010.1080p.BluRay.x264-SPARKS.mkv"),
        file_size=10_000_000,
        media_type="movie",
        title="Inception",
        year=2010,
        release_group="SPARKS",
        resolution="1080p",
        source="Blu-ray",
    )
    c_weak = score_candidate(
        media,
        SubtitleCandidate("1", "p", "en", "English", "Inception.2010.CAM-XviD"),
        cfg,
    )
    c_group = score_candidate(
        media,
        SubtitleCandidate("2", "p", "en", "English", "Inception.2010.1080p.BluRay.x264-SPARKS"),
        cfg,
    )
    c_hash = score_candidate(
        media,
        SubtitleCandidate("3", "p", "en", "English", "Inception.2010.BluRay", hash_matched=True),
        cfg,
    )
    assert c_group.score > c_weak.score
    assert c_hash.score > c_group.score
    assert "Exact Hash" in c_hash.matches
    assert "Group:SPARKS" in c_group.matches


def test_engine_search_preview_caches_before_download(tmp_path: Path) -> None:
    vid = tmp_path / "Inception.2010.mkv"
    vid.write_bytes(b"\x00" * 512)
    media = MediaFile(path=vid, file_size=512, media_type="movie", title="Inception", year=2010)

    cand1 = SubtitleCandidate(
        id="c1",
        provider="good",
        language="en",
        language_name="English",
        release_name="Inception.2010.1080p.BluRay",
        score=60,
        confidence_pct=60,
    )
    good = _FakeProvider("good", items=[cand1])
    broken = _FakeProvider("broken", fail=True)

    cfg = AppConfig(enabled_providers=["good", "broken"], naming_mode="video_lang")
    engine = SubFetchEngine(
        config=cfg,
        providers={"good": good, "broken": broken},
        imdb_resolver=_DummyResolver(),
    )

    cands, warnings = engine.search_subtitles(media)
    assert len(cands) == 1
    assert len(warnings) == 1 and "broken" in warnings[0]

    preview = engine.preview_candidate(cands[0])
    assert "Sample cue line." in preview
    assert good.download_calls == 1

    res = engine.download_candidate(media, cands[0])
    assert res.success is True
    assert res.subtitle_path == tmp_path / "Inception.2010.en.srt"
    assert res.subtitle_path.exists()
    # Must reuse cached_content without hitting provider.download a second time
    assert good.download_calls == 1


def test_engine_auto_process_skip_and_fallback(tmp_path: Path) -> None:
    vid = tmp_path / "Movie.2024.mkv"
    vid.write_bytes(b"\x00" * 512)
    sub = tmp_path / "Movie.2024.en.srt"
    sub.write_text("existing", encoding="utf-8")

    media_existing = MediaFile(
        path=vid,
        file_size=512,
        media_type="movie",
        title="Movie",
        existing_subtitles=[sub],
    )
    engine = SubFetchEngine(
        config=AppConfig(skip_existing=True, enabled_providers=["empty"]),
        providers={"empty": _FakeProvider("empty", items=[])},
        imdb_resolver=_DummyResolver(),
    )
    skipped = engine.auto_process(media_existing)
    assert skipped.success is True
    assert skipped.source_kind == "skipped"

    # When no online candidate exists and embedded track exists, fallback extracts it
    media_emb = MediaFile(
        path=vid,
        file_size=512,
        media_type="movie",
        title="Movie",
        embedded_tracks=[EmbeddedTrack(stream_index=1, subtitle_index=0, codec_name="subrip", language="en")],
    )
    called: list[int] = []

    def fake_extract(media_obj, track, output_path=None, convert_to_srt=True):
        called.append(track.stream_index)
        from subfetch.models import DownloadResult

        return DownloadResult(media_obj.path, sub, True, "embedded", "ffmpeg", "en", "Extracted")

    engine.extract_track = fake_extract  # type: ignore[method-assign]
    fallback_res = engine.auto_process(media_emb, overwrite=True)
    assert fallback_res.success is True
    assert fallback_res.source_kind == "embedded"
    assert called == [1]
