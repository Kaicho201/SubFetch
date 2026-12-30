"""Tests for SubFetch v0.2.0 features (sync, clean, convert, merge, mux, backups, multi-lang, updates)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from typer.testing import CliRunner

from subfetch import __version__
from subfetch.cli import app
from subfetch.engine import SubFetchEngine, check_for_updates
from subfetch.gui import MainWindow, SettingsDialog
from subfetch.media import analyze_media_file, mux_subtitle_into_video
from subfetch.models import AppConfig, MediaFile, SubtitleCandidate
from subfetch.providers import BaseSubtitleProvider, ImdbResolver
from subfetch.subtitles import (
    clean_subtitle_text,
    convert_subtitle_format,
    merge_bilingual_subtitles,
    shift_subtitle_timing,
)

runner = CliRunner()


class _DummyResolver(ImdbResolver):
    def resolve(self, media: MediaFile, title_override: str | None = None) -> str | None:
        return "tt1375666"


class _MultiLangFakeProvider(BaseSubtitleProvider):
    name = "fake"

    def search(self, media, languages, config, *, imdb_id=None, query_override=None):
        cands = []
        for idx, lang in enumerate(languages):
            cands.append(
                SubtitleCandidate(
                    id=f"c-{lang}-{idx}",
                    provider=self.name,
                    language=lang,
                    language_name=lang.upper(),
                    release_name=f"{media.title}.{lang}",
                    score=80 - idx,
                    confidence_pct=80 - idx,
                )
            )
        return cands

    def download(self, candidate: SubtitleCandidate, config: AppConfig) -> bytes:
        return f"1\n00:00:01,000 --> 00:00:03,000\nLine in {candidate.language}\n".encode("utf-8")


def test_shift_subtitle_timing_and_fps() -> None:
    srt = "1\n00:00:01,000 --> 00:00:03,000\nFirst line\n\n2\n00:00:10,000 --> 00:00:12,000\nSecond line\n"
    shifted = shift_subtitle_timing(srt, shift_ms=1500).decode("utf-8")
    assert "00:00:02,500 --> 00:00:04,500" in shifted

    clamped = shift_subtitle_timing(srt, shift_ms=-5000).decode("utf-8")
    assert "00:00:00,000" in clamped

    fps_scaled = shift_subtitle_timing(srt, from_fps=24.0, to_fps=48.0).decode("utf-8")
    assert "00:00:05,000 --> 00:00:06,000" in fps_scaled


def test_clean_convert_and_merge_subtitles() -> None:
    dirty_srt = (
        "1\n00:00:00,500 --> 00:00:02,000\nAdvertise your product on OpenSubtitles.org\n\n"
        "2\n00:00:03,000 --> 00:00:06,000\n[DOOR CREAKS] Hello there!\n\n"
        "3\n00:00:05,500 --> 00:00:07,500\n(SIGHS)\n"
    )
    cleaned, removed = clean_subtitle_text(dirty_srt, strip_ads=True, strip_sdh=True, fix_overlaps=True)
    text = cleaned.decode("utf-8")
    assert "OpenSubtitles.org" not in text
    assert "[DOOR CREAKS]" not in text
    assert "Hello there!" in text
    assert "SIGHS" not in text
    assert removed == 2

    ass_bytes = convert_subtitle_format(cleaned, "ass")
    assert b"[Script Info]" in ass_bytes
    vtt_bytes = convert_subtitle_format(cleaned, "vtt")
    assert b"WEBVTT" in vtt_bytes

    top = "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n2\n00:00:10,000 --> 00:00:12,000\nWorld\n"
    bottom = "1\n00:00:01,200 --> 00:00:03,100\nHola\n"
    merged = merge_bilingual_subtitles(top, bottom).decode("utf-8")
    assert "Hello\nHola" in merged
    assert "World" in merged


def test_backup_and_multi_lang_auto_process(tmp_path: Path) -> None:
    vid = tmp_path / "Inception.2010.mkv"
    vid.write_bytes(b"\x00" * 512)
    existing_en = tmp_path / "Inception.2010.en.srt"
    existing_en.write_text("old en", encoding="utf-8")

    media = MediaFile(
        path=vid,
        file_size=512,
        media_type="movie",
        title="Inception",
        year=2010,
        existing_subtitles=[existing_en],
    )
    cfg = AppConfig(
        languages=["en", "hi"],
        download_all_languages=True,
        skip_existing=True,
        backup_existing=True,
        enabled_providers=["fake"],
    )
    engine = SubFetchEngine(config=cfg, providers={"fake": _MultiLangFakeProvider()}, imdb_resolver=_DummyResolver())

    # With skip_existing=True, skips 'en' and downloads missing 'hi'
    res = engine.auto_process(media)
    assert res.success is True
    assert (tmp_path / "Inception.2010.hi.srt").exists()
    assert existing_en.read_text(encoding="utf-8") == "old en"

    # With overwrite=True and backup_existing=True, creates .bak before overwriting
    res2 = engine.auto_process(media, overwrite=True)
    assert res2.success is True
    assert len(res2.saved_paths) == 2
    assert (tmp_path / "Inception.2010.en.srt.bak").read_text(encoding="utf-8") == "old en"
    assert "Line in en" in existing_en.read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg not installed")
def test_ffmpeg_mux_subtitle_into_video(tmp_path: Path) -> None:
    mkv_in = tmp_path / "Clip.2024.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=160x90:d=1",
            "-c:v",
            "libx264",
            str(mkv_in),
        ],
        check=True,
    )
    srt_in = tmp_path / "Clip.2024.es.srt"
    srt_in.write_text("1\n00:00:00,000 --> 00:00:00,900\nHola mundo\n", encoding="utf-8")

    muxed = mux_subtitle_into_video(mkv_in, srt_in, language="es", title="Spanish Muxed")
    assert muxed.exists()
    probed = analyze_media_file(muxed, probe=True)
    assert len(probed.embedded_tracks) == 1
    assert probed.embedded_tracks[0].language == "es"
    assert probed.embedded_tracks[0].title == "Spanish Muxed"


def test_check_for_updates(monkeypatch) -> None:
    class _FakeResp:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict:
            return self._payload

    monkeypatch.setattr(
        "subfetch.engine.requests.get",
        lambda *a, **kw: _FakeResp({"tag_name": "v9.9.0", "html_url": "https://example.com/rel"}),
    )
    res = check_for_updates(current_version=__version__)
    assert res["update_available"] is True
    assert res["latest"] == "9.9.0"

    monkeypatch.setattr(
        "subfetch.engine.requests.get",
        lambda *a, **kw: _FakeResp({"tag_name": f"v{__version__}", "html_url": "https://example.com/rel"}),
    )
    res_same = check_for_updates(current_version=__version__)
    assert res_same["update_available"] is False


def test_cli_sync_clean_convert_merge(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SUBFETCH_CONFIG", str(tmp_path / "cfg.json"))
    sub1 = tmp_path / "a.srt"
    sub2 = tmp_path / "b.srt"
    sub1.write_text("1\n00:00:01,000 --> 00:00:02,000\nAdvertise your product on OpenSubtitles.org\n\n2\n00:00:03,000 --> 00:00:05,000\n[MUSIC] Hello\n", encoding="utf-8")
    sub2.write_text("1\n00:00:03,100 --> 00:00:05,100\nNamaste\n", encoding="utf-8")

    assert runner.invoke(app, ["clean", str(sub1), "--strip-sdh"]).exit_code == 0
    assert (tmp_path / "a.srt.bak").exists()
    assert "Hello" in sub1.read_text(encoding="utf-8")
    assert "OpenSubtitles.org" not in sub1.read_text(encoding="utf-8")

    assert runner.invoke(app, ["sync", str(sub1), "--shift-ms", "1000", "--no-backup"]).exit_code == 0
    assert "00:00:04,000" in sub1.read_text(encoding="utf-8")

    assert runner.invoke(app, ["convert", str(sub1), "--to", "vtt"]).exit_code == 0
    assert (tmp_path / "a.vtt").exists()

    assert runner.invoke(app, ["merge", str(sub1), str(sub2)]).exit_code == 0
    assert (tmp_path / "a.bilingual.srt").exists()


def test_gui_subtitle_tools_and_settings(tmp_path: Path, monkeypatch) -> None:
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("SUBFETCH_CONFIG", str(tmp_path / "cfg.json"))

    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None

    dlg = SettingsDialog(AppConfig(download_all_languages=True, backup_existing=False))
    updated = dlg.to_config()
    assert updated.download_all_languages is True
    assert updated.backup_existing is False
    dlg.close()

    vid = tmp_path / "Test.2024.mkv"
    vid.write_bytes(b"\x00" * 512)
    srt = tmp_path / "Test.2024.en.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,500\n[NOISE] Line one\n", encoding="utf-8")

    win = MainWindow()
    media = MediaFile(path=vid, file_size=512, media_type="movie", title="Test", existing_subtitles=[srt])
    win.media_files = [media]
    win._refresh_media_table()
    win.media_table.selectRow(0)

    assert win.tool_sub_combo.count() == 1
    assert "Line one" in win.tool_preview_box.toPlainText()

    win.spin_shift_ms.setValue(1000)
    win._on_apply_sync(save=False)
    assert "00:00:02" in win.tool_preview_box.toPlainText()

    win.cb_strip_sdh.setChecked(True)
    win._on_clean_subtitle()
    assert "[NOISE]" not in srt.read_text(encoding="utf-8")
    win.close()
