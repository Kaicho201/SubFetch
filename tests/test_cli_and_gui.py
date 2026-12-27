"""Tests for the Typer CLI and PySide6 Desktop GUI."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QApplication
from typer.testing import CliRunner

from subfetch.cli import app
from subfetch.gui import MainWindow, SettingsDialog
from subfetch.models import AppConfig, MediaFile, SubtitleCandidate

runner = CliRunner()


def test_cli_version_and_config(tmp_path: Path, monkeypatch) -> None:
    cfg_file = tmp_path / "cfg.json"
    monkeypatch.setenv("SUBFETCH_CONFIG", str(cfg_file))

    res_ver = runner.invoke(app, ["version"])
    assert res_ver.exit_code == 0
    assert "SubFetch" in res_ver.stdout

    res_set = runner.invoke(
        app,
        ["config", "set", "--lang", "en,hi", "--naming", "video_only", "--subdl-key", "secret123"],
    )
    assert res_set.exit_code == 0
    assert cfg_file.exists()

    res_show = runner.invoke(app, ["config", "show"])
    assert res_show.exit_code == 0
    assert "en, hi" in res_show.stdout
    assert "video_only" in res_show.stdout
    assert "secret123" not in res_show.stdout
    assert "***configured***" in res_show.stdout


def test_cli_info_on_sample_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SUBFETCH_CONFIG", str(tmp_path / "cfg.json"))
    vid = tmp_path / "The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv"
    vid.write_bytes(b"\x00" * 1024)

    res = runner.invoke(app, ["info", str(vid)])
    assert res.exit_code == 0
    assert "The Matrix (1999)" in res.stdout
    assert "GROUP" in res.stdout


def test_gui_offscreen_smoke(tmp_path: Path, monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("SUBFETCH_CONFIG", str(tmp_path / "cfg.json"))

    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None

    win = MainWindow()
    vid = tmp_path / "Inception.2010.1080p.mkv"
    vid.write_bytes(b"\x00" * 512)
    media = MediaFile(path=vid, file_size=512, media_type="movie", title="Inception", year=2010)

    win.media_files = [media]
    win.media_statuses[media.path] = "Ready"
    win._refresh_media_table()
    win.media_table.selectRow(0)
    assert "Inception (2010)" in win.selected_title_lbl.text()

    cand = SubtitleCandidate(
        id="c1",
        provider="opensubtitles_v3",
        language="en",
        language_name="English",
        release_name="Inception.2010.1080p.BluRay",
        score=70,
        confidence_pct=70,
        matches=["Title", "2010"],
        cached_content=b"1\n00:00:02,000 --> 00:00:04,000\nWake up.\n",
    )
    win._populate_candidates([cand])
    assert win.cand_table.rowCount() == 1
    win.cand_table.selectRow(0)
    assert "Wake up." in win.preview_box.toPlainText()

    dlg = SettingsDialog(AppConfig(languages=["en", "es"], naming_mode="video_only"))
    updated = dlg.to_config()
    assert updated.languages == ["en", "es"]
    assert updated.naming_mode == "video_only"

    dlg.close()
    win.close()


def test_gui_missing_ffmpeg_guidance(tmp_path: Path, monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("SUBFETCH_CONFIG", str(tmp_path / "cfg.json"))
    monkeypatch.setattr("subfetch.gui.has_ffmpeg", lambda: (False, False))

    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None

    win = MainWindow()
    assert "FFmpeg: Missing" in win.ffmpeg_status_lbl.text()

    vid = tmp_path / "Movie.2024.mkv"
    vid.write_bytes(b"\x00" * 512)
    media = MediaFile(path=vid, file_size=512, media_type="movie", title="Movie")
    win.media_files = [media]
    win._refresh_media_table()
    win.media_table.selectRow(0)
    assert "winget install Gyan.FFmpeg.Essentials" in win.emb_banner.text()
    win.close()
