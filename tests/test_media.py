"""Tests for media hashing, scanning, naming, and FFmpeg embedded extraction."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from subfetch.media import (
    analyze_media_file,
    compute_opensubtitles_hash,
    extract_embedded_track,
    find_existing_subtitles,
    resolve_subtitle_output_path,
    scan_media_paths,
)
from subfetch.models import AppConfig


def test_opensubtitles_hash_small_file_returns_none(tmp_path: Path) -> None:
    small = tmp_path / "tiny.mkv"
    small.write_bytes(b"abc" * 100)
    assert compute_opensubtitles_hash(small) is None


def test_opensubtitles_hash_deterministic(tmp_path: Path) -> None:
    video = tmp_path / "sample.mkv"
    # 128 KB + 1024 bytes of zeros -> hash equals exact file size
    size = 65536 * 2 + 1024
    video.write_bytes(b"\x00" * size)
    expected = f"{size:016x}"
    assert compute_opensubtitles_hash(video) == expected


def test_find_existing_subtitles_boundary(tmp_path: Path) -> None:
    vid = tmp_path / "Dune.2021.mkv"
    vid.write_bytes(b"")
    (tmp_path / "Dune.2021.en.srt").write_text("1", encoding="utf-8")
    (tmp_path / "Dune.2021.srt").write_text("1", encoding="utf-8")
    # Should NOT match a different movie whose name starts with the same prefix
    (tmp_path / "Dune.2021 Part Two.en.srt").write_text("1", encoding="utf-8")

    found = [p.name for p in find_existing_subtitles(vid)]
    assert found == ["Dune.2021.en.srt", "Dune.2021.srt"]


def test_resolve_subtitle_output_path(tmp_path: Path) -> None:
    vid = tmp_path / "Movie.2024.1080p.mkv"
    cfg_lang = AppConfig(naming_mode="video_lang")
    cfg_only = AppConfig(naming_mode="video_only")

    assert resolve_subtitle_output_path(vid, "en", cfg_lang).name == "Movie.2024.1080p.en.srt"
    assert resolve_subtitle_output_path(vid, "en", cfg_lang, forced=True).name == "Movie.2024.1080p.en.forced.srt"
    assert resolve_subtitle_output_path(vid, "en", cfg_only).name == "Movie.2024.1080p.srt"


def test_scan_media_paths_filters_samples_and_parses_metadata(tmp_path: Path) -> None:
    ep = tmp_path / "Shows" / "Breaking.Bad.S02E03.1080p.BluRay.x264-DEMAND.mkv"
    ep.parent.mkdir(parents=True)
    ep.write_bytes(b"\x00" * 1024)

    sample = tmp_path / "Shows" / "Breaking.Bad.S02E03-sample.mkv"
    sample.write_bytes(b"\x00" * 1024)

    items = scan_media_paths([tmp_path, ep], recursive=True, probe=False)
    assert len(items) == 1
    m = items[0]
    assert m.media_type == "episode"
    assert m.title.lower() == "breaking bad"
    assert m.season == 2
    assert m.episode == 3
    assert m.release_group == "DEMAND"
    assert m.resolution == "1080p"


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg not installed")
def test_ffmpeg_probe_and_extract_embedded_subtitle(tmp_path: Path) -> None:
    srt_in = tmp_path / "source.srt"
    srt_in.write_text(
        "1\n00:00:00,000 --> 00:00:00,800\nHello embedded world!\n\n",
        encoding="utf-8",
    )
    mkv_out = tmp_path / "Test.Movie.2024.mkv"
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=160x90:d=1",
        "-i",
        str(srt_in),
        "-c:v",
        "libx264",
        "-c:s",
        "srt",
        "-metadata:s:s:0",
        "language=eng",
        "-metadata:s:s:0",
        "title=English Main",
        str(mkv_out),
    ]
    subprocess.run(cmd, check=True)

    media = analyze_media_file(mkv_out, probe=True)
    assert len(media.embedded_tracks) == 1
    track = media.embedded_tracks[0]
    assert track.language == "en"
    assert track.title == "English Main"
    assert track.is_text_based is True

    extracted = extract_embedded_track(mkv_out, track, config=AppConfig(naming_mode="video_lang"))
    assert extracted.exists()
    assert extracted.name == "Test.Movie.2024.en.srt"
    assert "Hello embedded world!" in extracted.read_text(encoding="utf-8")
