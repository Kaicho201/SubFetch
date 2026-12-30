"""PySide6 Desktop GUI for SubFetch."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QDragEnterEvent, QDropEvent, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from subfetch import __version__
from subfetch.config import COMMON_LANGUAGES, load_config, normalize_lang_code, save_config
from subfetch.engine import SubFetchEngine, check_for_updates
from subfetch.media import (
    VIDEO_EXTENSIONS,
    backup_existing_file,
    find_existing_subtitles,
    has_ffmpeg,
    mux_subtitle_into_video,
)
from subfetch.models import AppConfig, DownloadResult, EmbeddedTrack, MediaFile, SubtitleCandidate
from subfetch.providers import PROVIDER_METADATA
from subfetch.subtitles import (
    clean_subtitle_text,
    convert_subtitle_format,
    format_subtitle_preview,
    merge_bilingual_subtitles,
    shift_subtitle_timing,
)

DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #0f141c;
    color: #e6edf3;
    font-family: "Segoe UI", sans-serif;
    font-size: 10pt;
}
QWidget {
    color: #e6edf3;
}
QFrame#HeaderBar, QFrame#Card {
    background-color: #161d27;
    border: 1px solid #263040;
    border-radius: 8px;
}
QPushButton {
    background-color: #212b38;
    color: #e6edf3;
    border: 1px solid #303d4f;
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #2a3647;
    border-color: #4b5d75;
}
QPushButton:disabled {
    background-color: #171d26;
    color: #6b7684;
    border-color: #232b36;
}
QPushButton#PrimaryBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#PrimaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#PrimaryBtn:disabled {
    background-color: #1e3a5f;
    color: #8fa9c9;
    border-color: #264875;
}
QPushButton#SuccessBtn {
    background-color: #15803d;
    border-color: #22c55e;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#SuccessBtn:hover {
    background-color: #166534;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background-color: #0d1117;
    color: #e6edf3;
    border: 1px solid #2d3748;
    border-radius: 6px;
    padding: 5px 8px;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {
    border-color: #3b82f6;
}
QTableWidget {
    background-color: #0d1117;
    alternate-background-color: #121821;
    gridline-color: #1f2937;
    border: 1px solid #263040;
    border-radius: 6px;
    selection-background-color: #1e3a5f;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #161d27;
    color: #9fb0c3;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #263040;
    border-right: 1px solid #1f2937;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #263040;
    border-radius: 6px;
    background-color: #131922;
    top: -1px;
}
QTabBar::tab {
    background-color: #161d27;
    color: #9fb0c3;
    border: 1px solid #263040;
    border-bottom: none;
    padding: 7px 14px;
    margin-right: 2px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    background-color: #131922;
    color: #ffffff;
    border-bottom: 2px solid #3b82f6;
    font-weight: 600;
}
QGroupBox {
    border: 1px solid #263040;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: #9fb0c3;
}
QProgressBar {
    background-color: #0d1117;
    border: 1px solid #263040;
    border-radius: 5px;
    text-align: center;
    height: 16px;
}
QProgressBar::chunk {
    background-color: #3b82f6;
    border-radius: 4px;
}
QStatusBar {
    background-color: #161d27;
    border-top: 1px solid #263040;
    color: #9fb0c3;
}
"""


class WorkerSignals(QObject):
    """Signals emitted from background QRunnable tasks."""

    finished = Signal(object)
    error = Signal(str)
    progress = Signal(int, int, object)


class FunctionWorker(QRunnable):
    """Runs a callable in the Qt global thread pool without blocking the UI."""

    def __init__(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class SettingsDialog(QDialog):
    """Configuration dialog for languages, naming, providers, and API credentials."""

    def __init__(self, config: AppConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SubFetch Settings")
        self.resize(780, 680)
        self._config = config

        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        container = QWidget()
        form_root = QVBoxLayout(container)

        # 1. Languages & Naming
        general_group = QGroupBox("General && Subtitle Naming")
        general_form = QFormLayout(general_group)
        general_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.lang_input = QLineEdit(", ".join(config.languages))
        self.lang_input.setPlaceholderText("e.g. en, hi, es")
        general_form.addRow("Preferred Languages (comma-separated):", self.lang_input)

        self.naming_combo = QComboBox()
        self.naming_combo.addItem("Include language code (Movie.en.srt)", "video_lang")
        self.naming_combo.addItem("Match video name only (Movie.srt)", "video_only")
        idx = self.naming_combo.findData(config.naming_mode)
        if idx >= 0:
            self.naming_combo.setCurrentIndex(idx)
        general_form.addRow("Subtitle Filename Format:", self.naming_combo)

        self.hi_combo = QComboBox()
        self.hi_combo.addItem("Include Hearing Impaired (SDH)", "include")
        self.hi_combo.addItem("Exclude Hearing Impaired (SDH)", "exclude")
        self.hi_combo.addItem("Prefer/Only Hearing Impaired (SDH)", "only")
        hi_idx = self.hi_combo.findData(config.hearing_impaired)
        if hi_idx >= 0:
            self.hi_combo.setCurrentIndex(hi_idx)
        general_form.addRow("Hearing Impaired (SDH):", self.hi_combo)

        self.skip_existing_cb = QCheckBox("Skip files that already have external subtitles in Auto-Match")
        self.skip_existing_cb.setChecked(config.skip_existing)
        general_form.addRow("", self.skip_existing_cb)

        self.backup_existing_cb = QCheckBox("Create .bak backup before overwriting an existing subtitle")
        self.backup_existing_cb.setChecked(config.backup_existing)
        general_form.addRow("", self.backup_existing_cb)

        self.download_all_cb = QCheckBox("Download all preferred languages per video in Auto-Match")
        self.download_all_cb.setChecked(config.download_all_languages)
        general_form.addRow("", self.download_all_cb)

        self.prefer_embedded_cb = QCheckBox("Prefer extracting embedded subtitle tracks before searching online")
        self.prefer_embedded_cb.setChecked(config.prefer_embedded)
        general_form.addRow("", self.prefer_embedded_cb)
        form_root.addWidget(general_group)

        # 2. Enabled Providers
        prov_group = QGroupBox("Subtitle Providers")
        prov_layout = QVBoxLayout(prov_group)
        self.provider_checks: dict[str, QCheckBox] = {}
        for key, meta in PROVIDER_METADATA.items():
            label_text = f"{meta['label']} — {meta['description']}".replace("&", "&&")
            cb = QCheckBox(label_text)
            cb.setChecked(key in config.enabled_providers)
            self.provider_checks[key] = cb
            prov_layout.addWidget(cb)
        form_root.addWidget(prov_group)

        # 3. API Keys (optional)
        api_group = QGroupBox("Optional API Keys && Accounts (Higher Quotas && Exact Hash Matching)")
        api_form = QFormLayout(api_group)
        api_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.os_api_input = QLineEdit(config.opensubtitles_api_key)
        self.os_api_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.os_api_input.setPlaceholderText("Free consumer key from opensubtitles.com")
        api_form.addRow("OpenSubtitles.com API Key:", self.os_api_input)

        self.os_user_input = QLineEdit(config.opensubtitles_username)
        self.os_user_input.setPlaceholderText("OpenSubtitles.com username")
        api_form.addRow("OpenSubtitles.com Username:", self.os_user_input)

        self.os_pass_input = QLineEdit(config.opensubtitles_password)
        self.os_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.os_pass_input.setPlaceholderText("OpenSubtitles.com password")
        api_form.addRow("OpenSubtitles.com Password:", self.os_pass_input)

        self.subdl_key_input = QLineEdit(config.subdl_api_key)
        self.subdl_key_input.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        self.subdl_key_input.setPlaceholderText("Free API key from subdl.com panel")
        api_form.addRow("SubDL API Key:", self.subdl_key_input)

        hint = QLabel(
            "Tip: OpenSubtitles v3, BSPlayer Hash, and Gestdown work with zero API keys. "
            "Adding free OpenSubtitles.com or SubDL keys unlocks additional catalogs and higher daily limits."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #9fb0c3; font-size: 9pt;")
        api_form.addRow(hint)
        form_root.addWidget(api_group)

        scroll.setWidget(container)
        layout.addWidget(scroll)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def to_config(self) -> AppConfig:
        langs = []
        for raw in self.lang_input.text().split(","):
            norm = normalize_lang_code(raw)
            if norm and norm not in langs:
                langs.append(norm)
        if not langs:
            langs = ["en"]

        enabled = [key for key, cb in self.provider_checks.items() if cb.isChecked()]
        return AppConfig(
            languages=langs,
            naming_mode=str(self.naming_combo.currentData()),
            skip_existing=self.skip_existing_cb.isChecked(),
            backup_existing=self.backup_existing_cb.isChecked(),
            download_all_languages=self.download_all_cb.isChecked(),
            hearing_impaired=str(self.hi_combo.currentData()),
            prefer_embedded=self.prefer_embedded_cb.isChecked(),
            enabled_providers=enabled or ["opensubtitles_v3"],
            opensubtitles_api_key=self.os_api_input.text().strip(),
            opensubtitles_username=self.os_user_input.text().strip(),
            opensubtitles_password=self.os_pass_input.text(),
            subdl_api_key=self.subdl_key_input.text().strip(),
        )


class MainWindow(QMainWindow):
    """Main desktop GUI window for SubFetch."""

    def __init__(self, initial_paths: list[Path] | None = None) -> None:
        super().__init__()
        self.setWindowTitle(f"SubFetch v{__version__} — Media Subtitle Downloader & Extractor")
        self.resize(1280, 780)
        self.setAcceptDrops(True)

        self.config = load_config()
        self.engine = SubFetchEngine(config=self.config)
        self.thread_pool = QThreadPool.globalInstance()
        self._active_workers: set[FunctionWorker] = set()

        self.media_files: list[MediaFile] = []
        self.media_statuses: dict[Path, str] = {}
        self.candidates_cache: dict[Path, list[SubtitleCandidate]] = {}
        self.current_candidates: list[SubtitleCandidate] = []
        self._busy_count = 0

        self._build_ui()
        self._sync_lang_combo()
        self._update_ffmpeg_status()

        if initial_paths:
            self._add_paths_async(initial_paths)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 8)
        root.setSpacing(10)

        # --- Top Toolbar ---
        toolbar = QFrame()
        toolbar.setObjectName("HeaderBar")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(12, 10, 12, 10)
        tb_layout.setSpacing(8)

        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        app_lbl = QLabel("SubFetch")
        app_lbl.setStyleSheet("font-size: 14pt; font-weight: 700; color: #ffffff;")
        sub_lbl = QLabel("Drag & drop videos or folders anywhere")
        sub_lbl.setStyleSheet("font-size: 8.5pt; color: #9fb0c3;")
        title_col.addWidget(app_lbl)
        title_col.addWidget(sub_lbl)
        tb_layout.addLayout(title_col)

        tb_layout.addSpacing(12)

        self.btn_add_files = QPushButton("+ Add Videos...")
        self.btn_add_files.clicked.connect(self._on_add_files)
        tb_layout.addWidget(self.btn_add_files)

        self.btn_add_folder = QPushButton("+ Add Folder...")
        self.btn_add_folder.clicked.connect(self._on_add_folder)
        tb_layout.addWidget(self.btn_add_folder)

        self.btn_clear = QPushButton("Clear")
        self.btn_clear.clicked.connect(self._on_clear_queue)
        tb_layout.addWidget(self.btn_clear)

        tb_layout.addStretch(1)

        tb_layout.addWidget(QLabel("Language:"))
        self.lang_combo = QComboBox()
        self.lang_combo.setMinimumWidth(160)
        self.lang_combo.currentIndexChanged.connect(self._on_quick_lang_changed)
        tb_layout.addWidget(self.lang_combo)

        self.btn_auto_all = QPushButton("Auto-Match All")
        self.btn_auto_all.setObjectName("PrimaryBtn")
        self.btn_auto_all.clicked.connect(self._on_auto_match_all)
        tb_layout.addWidget(self.btn_auto_all)

        self.btn_updates = QPushButton("Updates")
        self.btn_updates.clicked.connect(self._on_check_updates)
        tb_layout.addWidget(self.btn_updates)

        self.btn_settings = QPushButton("Settings...")
        self.btn_settings.clicked.connect(self._on_open_settings)
        tb_layout.addWidget(self.btn_settings)

        root.addWidget(toolbar)

        # --- Center Split View ---
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left Pane: Media Queue
        left_card = QFrame()
        left_card.setObjectName("Card")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        queue_header = QHBoxLayout()
        queue_lbl = QLabel("Media Queue")
        queue_lbl.setStyleSheet("font-size: 11pt; font-weight: 600;")
        self.queue_count_lbl = QLabel("0 files")
        self.queue_count_lbl.setStyleSheet("color: #9fb0c3;")
        queue_header.addWidget(queue_lbl)
        queue_header.addStretch(1)
        queue_header.addWidget(self.queue_count_lbl)
        left_layout.addLayout(queue_header)

        self.media_table = QTableWidget(0, 5)
        self.media_table.setHorizontalHeaderLabels(["File", "Title", "Subs", "Emb", "Status"])
        self.media_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.media_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.media_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.media_table.setAlternatingRowColors(True)
        self.media_table.verticalHeader().setVisible(False)
        m_header = self.media_table.horizontalHeader()
        m_header.setStretchLastSection(False)
        m_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        m_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        m_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        m_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        m_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.media_table.setColumnWidth(1, 130)
        self.media_table.itemSelectionChanged.connect(self._on_media_selected)
        left_layout.addWidget(self.media_table)

        splitter.addWidget(left_card)

        # Right Pane: Selected Media Details + Candidates / Embedded Tabs
        right_card = QFrame()
        right_card.setObjectName("Card")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(8)

        # Media Summary Banner
        info_row = QHBoxLayout()
        self.selected_title_lbl = QLabel("Select or drop a video file to begin")
        self.selected_title_lbl.setStyleSheet("font-size: 11.5pt; font-weight: 600;")
        info_row.addWidget(self.selected_title_lbl, 1)

        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.setEnabled(False)
        self.btn_open_folder.clicked.connect(self._on_open_media_folder)
        info_row.addWidget(self.btn_open_folder)

        self.btn_auto_one = QPushButton("Auto-Match Selected")
        self.btn_auto_one.setObjectName("SuccessBtn")
        self.btn_auto_one.setEnabled(False)
        self.btn_auto_one.clicked.connect(self._on_auto_match_selected)
        info_row.addWidget(self.btn_auto_one)
        right_layout.addLayout(info_row)

        self.selected_meta_lbl = QLabel("Hash, release info, and embedded stream summary will appear here.")
        self.selected_meta_lbl.setStyleSheet("color: #9fb0c3; font-size: 9pt;")
        self.selected_meta_lbl.setWordWrap(True)
        right_layout.addWidget(self.selected_meta_lbl)

        # Search Bar for Selected Video
        search_row = QHBoxLayout()
        self.query_input = QLineEdit()
        self.query_input.setPlaceholderText("Optional custom search title (leave blank to match video hash & metadata)...")
        self.query_input.returnPressed.connect(self._on_search_selected)
        search_row.addWidget(self.query_input, 1)

        self.btn_search = QPushButton("Search Subtitles")
        self.btn_search.setObjectName("PrimaryBtn")
        self.btn_search.setEnabled(False)
        self.btn_search.clicked.connect(self._on_search_selected)
        search_row.addWidget(self.btn_search)
        right_layout.addLayout(search_row)

        # Tabs: Online Candidates vs Embedded Tracks
        self.tabs = QTabWidget()

        # Tab 1: Online Candidates
        online_tab = QWidget()
        online_layout = QVBoxLayout(online_tab)
        online_layout.setContentsMargins(8, 8, 8, 8)
        online_layout.setSpacing(8)

        self.cand_table = QTableWidget(0, 6)
        self.cand_table.setHorizontalHeaderLabels(
            ["Score", "Lang", "Provider", "Release / Filename", "Flags", "Match Signals"]
        )
        self.cand_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.cand_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.cand_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.cand_table.setAlternatingRowColors(True)
        self.cand_table.verticalHeader().setVisible(False)
        c_header = self.cand_table.horizontalHeader()
        c_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        c_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        c_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        c_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        c_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        c_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self.cand_table.setColumnWidth(5, 190)
        self.cand_table.itemSelectionChanged.connect(self._on_candidate_selected)
        self.cand_table.itemDoubleClicked.connect(lambda _: self._on_preview_candidate())
        online_layout.addWidget(self.cand_table, 3)

        cand_actions = QHBoxLayout()
        self.cand_info_lbl = QLabel("Click 'Search Subtitles' or 'Auto-Match Selected'.")
        self.cand_info_lbl.setStyleSheet("color: #9fb0c3;")
        cand_actions.addWidget(self.cand_info_lbl, 1)

        self.btn_preview = QPushButton("Preview Lines")
        self.btn_preview.setEnabled(False)
        self.btn_preview.clicked.connect(self._on_preview_candidate)
        cand_actions.addWidget(self.btn_preview)

        self.btn_download = QPushButton("Download Selected")
        self.btn_download.setObjectName("SuccessBtn")
        self.btn_download.setEnabled(False)
        self.btn_download.clicked.connect(self._on_download_candidate)
        cand_actions.addWidget(self.btn_download)
        online_layout.addLayout(cand_actions)

        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setAcceptDrops(False)
        self.preview_box.setFont(QFont("Consolas", 9))
        self.preview_box.setPlaceholderText("Select a subtitle candidate and click 'Preview Lines' (or double-click) to inspect dialogue & sync timestamps before saving...")
        self.preview_box.setMaximumHeight(175)
        online_layout.addWidget(self.preview_box, 1)

        self.tabs.addTab(online_tab, "Online Candidates (0)")

        # Tab 2: Embedded Tracks
        emb_tab = QWidget()
        emb_layout = QVBoxLayout(emb_tab)
        emb_layout.setContentsMargins(8, 8, 8, 8)
        emb_layout.setSpacing(8)

        self.emb_banner = QLabel("Embedded subtitle streams inside the video container (extracted via FFmpeg).")
        self.emb_banner.setStyleSheet("color: #9fb0c3;")
        self.emb_banner.setWordWrap(True)
        emb_layout.addWidget(self.emb_banner)

        self.emb_table = QTableWidget(0, 5)
        self.emb_table.setHorizontalHeaderLabels(["Track", "Lang", "Codec", "Title", "Flags"])
        self.emb_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.emb_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.emb_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.emb_table.setAlternatingRowColors(True)
        self.emb_table.verticalHeader().setVisible(False)
        e_header = self.emb_table.horizontalHeader()
        e_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        e_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        e_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        e_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        e_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.emb_table.itemSelectionChanged.connect(self._on_embedded_selected)
        emb_layout.addWidget(self.emb_table, 1)

        emb_actions = QHBoxLayout()
        emb_actions.addStretch(1)
        self.btn_extract_srt = QPushButton("Extract as .srt")
        self.btn_extract_srt.setObjectName("SuccessBtn")
        self.btn_extract_srt.setEnabled(False)
        self.btn_extract_srt.clicked.connect(lambda: self._on_extract_selected(convert_to_srt=True))
        emb_actions.addWidget(self.btn_extract_srt)

        self.btn_extract_raw = QPushButton("Extract Native Codec")
        self.btn_extract_raw.setEnabled(False)
        self.btn_extract_raw.clicked.connect(lambda: self._on_extract_selected(convert_to_srt=False))
        emb_actions.addWidget(self.btn_extract_raw)
        emb_layout.addLayout(emb_actions)

        self.tabs.addTab(emb_tab, "Embedded Tracks (0)")

        # Tab 3: Subtitle Tools (Sync, Clean, Convert, Merge, Mux)
        tools_tab = QWidget()
        tools_layout = QVBoxLayout(tools_tab)
        tools_layout.setContentsMargins(8, 8, 8, 8)
        tools_layout.setSpacing(8)

        file_row = QHBoxLayout()
        file_row.addWidget(QLabel("Subtitle File:"))
        self.tool_sub_combo = QComboBox()
        self.tool_sub_combo.setMinimumWidth(260)
        self.tool_sub_combo.currentIndexChanged.connect(self._on_tool_sub_changed)
        file_row.addWidget(self.tool_sub_combo, 1)

        self.btn_tool_browse = QPushButton("Browse...")
        self.btn_tool_browse.clicked.connect(self._on_tool_browse)
        file_row.addWidget(self.btn_tool_browse)

        self.btn_tool_reload = QPushButton("Preview")
        self.btn_tool_reload.clicked.connect(self._on_tool_reload_preview)
        file_row.addWidget(self.btn_tool_reload)
        tools_layout.addLayout(file_row)

        # Timing & FPS Resync Row
        sync_group = QGroupBox("Timing Shift && FPS Resync")
        sync_row = QHBoxLayout(sync_group)
        sync_row.addWidget(QLabel("Shift:"))
        self.spin_shift_ms = QSpinBox()
        self.spin_shift_ms.setRange(-600000, 600000)
        self.spin_shift_ms.setSingleStep(100)
        self.spin_shift_ms.setSuffix(" ms")
        sync_row.addWidget(self.spin_shift_ms)

        sync_row.addWidget(QLabel("From FPS:"))
        self.combo_from_fps = QComboBox()
        self.combo_from_fps.addItems(["Keep", "23.976", "24.000", "25.000", "29.970"])
        sync_row.addWidget(self.combo_from_fps)

        sync_row.addWidget(QLabel("To FPS:"))
        self.combo_to_fps = QComboBox()
        self.combo_to_fps.addItems(["Keep", "23.976", "24.000", "25.000", "29.970"])
        sync_row.addWidget(self.combo_to_fps)

        self.btn_sync_preview = QPushButton("Preview Sync")
        self.btn_sync_preview.clicked.connect(lambda: self._on_apply_sync(save=False))
        sync_row.addWidget(self.btn_sync_preview)

        self.btn_sync_save = QPushButton("Save Resynced")
        self.btn_sync_save.setObjectName("SuccessBtn")
        self.btn_sync_save.clicked.connect(lambda: self._on_apply_sync(save=True))
        sync_row.addWidget(self.btn_sync_save)
        tools_layout.addWidget(sync_group)

        # Clean, Convert, Merge & Mux Row
        ops_group = QGroupBox("Clean, Convert, Bilingual Merge && Mux")
        ops_layout = QVBoxLayout(ops_group)
        clean_row = QHBoxLayout()
        self.cb_strip_ads = QCheckBox("Strip Promo/Ads")
        self.cb_strip_ads.setChecked(True)
        clean_row.addWidget(self.cb_strip_ads)
        self.cb_strip_sdh = QCheckBox("Strip [SDH]")
        clean_row.addWidget(self.cb_strip_sdh)
        self.cb_fix_overlaps = QCheckBox("Fix Overlaps")
        self.cb_fix_overlaps.setChecked(True)
        clean_row.addWidget(self.cb_fix_overlaps)

        self.btn_clean_save = QPushButton("Clean && Save")
        self.btn_clean_save.clicked.connect(self._on_clean_subtitle)
        clean_row.addWidget(self.btn_clean_save)
        clean_row.addStretch(1)

        self.combo_convert_fmt = QComboBox()
        self.combo_convert_fmt.addItems(["srt", "ass", "vtt"])
        clean_row.addWidget(self.combo_convert_fmt)
        self.btn_convert = QPushButton("Convert Copy")
        self.btn_convert.clicked.connect(self._on_convert_subtitle)
        clean_row.addWidget(self.btn_convert)
        ops_layout.addLayout(clean_row)

        extra_row = QHBoxLayout()
        self.btn_merge_bilingual = QPushButton("Merge Bilingual...")
        self.btn_merge_bilingual.clicked.connect(self._on_merge_bilingual)
        extra_row.addWidget(self.btn_merge_bilingual)

        self.btn_mux_video = QPushButton("Mux Into Selected Video (.subbed)")
        self.btn_mux_video.setObjectName("PrimaryBtn")
        self.btn_mux_video.clicked.connect(self._on_mux_subtitle)
        extra_row.addWidget(self.btn_mux_video)
        extra_row.addStretch(1)
        ops_layout.addLayout(extra_row)
        tools_layout.addWidget(ops_group)

        self.tool_preview_box = QPlainTextEdit()
        self.tool_preview_box.setReadOnly(True)
        self.tool_preview_box.setAcceptDrops(False)
        self.tool_preview_box.setFont(QFont("Consolas", 9))
        self.tool_preview_box.setPlaceholderText("Select an existing subtitle file (or Browse...) to inspect, resync, clean, convert, merge, or mux...")
        tools_layout.addWidget(self.tool_preview_box, 1)

        self.tabs.addTab(tools_tab, "Subtitle Tools")
        right_layout.addWidget(self.tabs, 1)

        splitter.addWidget(right_card)
        splitter.setSizes([510, 750])
        root.addWidget(splitter, 1)

        # --- Bottom Activity Log & Progress ---
        log_frame = QFrame()
        log_frame.setObjectName("Card")
        log_layout = QVBoxLayout(log_frame)
        log_layout.setContentsMargins(10, 6, 10, 8)
        log_layout.setSpacing(4)

        prog_row = QHBoxLayout()
        prog_lbl = QLabel("Activity Log")
        prog_lbl.setStyleSheet("font-weight: 600; font-size: 9.5pt;")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self.progress_bar.setMaximumWidth(280)
        prog_row.addWidget(prog_lbl)
        prog_row.addStretch(1)
        prog_row.addWidget(self.progress_bar)
        log_layout.addLayout(prog_row)

        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setAcceptDrops(False)
        self.log_box.setMaximumHeight(95)
        self.log_box.setFont(QFont("Consolas", 8.5))
        log_layout.addWidget(self.log_box)
        root.addWidget(log_frame)

        # Status Bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.ffmpeg_status_lbl = QLabel()
        self.status_bar.addPermanentWidget(self.ffmpeg_status_lbl)
        self.status_bar.showMessage("Ready. Drop video files or folders to start.")

    def _sync_lang_combo(self) -> None:
        self.lang_combo.blockSignals(True)
        self.lang_combo.clear()
        current_key = ",".join(self.config.languages)
        presets: list[tuple[str, list[str]]] = [
            (f"Configured ({current_key})", list(self.config.languages)),
        ]
        for code, name in COMMON_LANGUAGES[:12]:
            if code != current_key:
                presets.append((f"{name} ({code})", [code]))
        if current_key != "en,hi":
            presets.append(("English + Hindi (en, hi)", ["en", "hi"]))
        for label, codes in presets:
            self.lang_combo.addItem(label, codes)
        self.lang_combo.setCurrentIndex(0)
        self.lang_combo.blockSignals(False)

    def _active_languages(self) -> list[str]:
        data = self.lang_combo.currentData()
        if isinstance(data, list) and data:
            return [normalize_lang_code(x) for x in data]
        return list(self.config.languages)

    def _update_ffmpeg_status(self) -> None:
        ffmpeg_ok, ffprobe_ok = has_ffmpeg()
        if ffmpeg_ok and ffprobe_ok:
            self.ffmpeg_status_lbl.setText("FFmpeg & FFprobe: Ready")
            self.ffmpeg_status_lbl.setToolTip("Embedded subtitle inspection and extraction enabled.")
        else:
            self.ffmpeg_status_lbl.setText("FFmpeg: Missing (online subtitles ready; install FFmpeg for embedded tracks)")
            self.ffmpeg_status_lbl.setToolTip(
                "Online subtitle search & download work normally.\n"
                "To extract embedded tracks from MKV/MP4 files, run:\n"
                "  winget install --id Gyan.FFmpeg.Essentials -e\n"
                "or run Repair-Dependencies.bat in the install folder."
            )

    def _append_log(self, message: str) -> None:
        self.log_box.appendPlainText(message)

    def _set_busy(self, delta: int, status_msg: str | None = None) -> None:
        self._busy_count = max(0, self._busy_count + delta)
        busy = self._busy_count > 0
        self.progress_bar.setVisible(busy)
        if busy and self.progress_bar.maximum() == 0:
            pass
        elif busy:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
        if status_msg:
            self.status_bar.showMessage(status_msg)

    def _run_async(
        self,
        fn: Callable[..., Any],
        on_done: Callable[[Any], None],
        status_msg: str,
        on_error: Callable[[str], None] | None = None,
    ) -> FunctionWorker:
        self._set_busy(1, status_msg)
        worker = FunctionWorker(fn)
        self._active_workers.add(worker)

        def _cleanup_and_done(res: Any) -> None:
            self._active_workers.discard(worker)
            self._set_busy(-1)
            on_done(res)

        def _cleanup_and_err(err: str) -> None:
            self._active_workers.discard(worker)
            self._set_busy(-1, f"Error: {err}")
            self._append_log(f"[ERROR] {err}")
            if on_error:
                on_error(err)

        worker.signals.finished.connect(_cleanup_and_done)
        worker.signals.error.connect(_cleanup_and_err)
        self.thread_pool.start(worker)
        return worker

    # --- Drag & Drop ---
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self._add_paths_async(paths)

    # --- Queue Management ---
    def _on_add_files(self) -> None:
        exts = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Video Files",
            "",
            f"Video Files ({exts});;All Files (*.*)",
        )
        if files:
            self._add_paths_async([Path(f) for f in files])

    def _on_add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Folder Containing Videos")
        if folder:
            self._add_paths_async([Path(folder)])

    def _on_clear_queue(self) -> None:
        self.media_files.clear()
        self.media_statuses.clear()
        self.candidates_cache.clear()
        self.current_candidates = []
        self._refresh_media_table()
        self._clear_details()
        self._append_log("Cleared media queue.")

    def _add_paths_async(self, paths: list[Path]) -> None:
        def _scan() -> list[MediaFile]:
            return self.engine.scan(paths, recursive=True, probe=True)

        def _done(scanned: list[MediaFile]) -> None:
            existing = {m.path for m in self.media_files}
            added = 0
            for item in scanned:
                if item.path not in existing:
                    self.media_files.append(item)
                    self.media_statuses[item.path] = "Has Subs" if item.has_subtitles else "Ready"
                    added += 1
            self._refresh_media_table()
            self._append_log(f"Scanned {len(scanned)} file(s), added {added} new item(s) to queue.")
            self.status_bar.showMessage(f"Queue ready ({len(self.media_files)} video files).")
            if added > 0 and self.media_table.currentRow() < 0 and self.media_files:
                self.media_table.selectRow(0)

        self._run_async(_scan, _done, "Scanning video files and embedded tracks...")

    def _refresh_media_table(self) -> None:
        selected_path = self._selected_media().path if self._selected_media() else None
        self.media_table.blockSignals(True)
        self.media_table.setRowCount(len(self.media_files))
        reselect_row = -1

        for row, media in enumerate(self.media_files):
            if media.path == selected_path:
                reselect_row = row
            status = self.media_statuses.get(media.path, "Ready")
            existing_txt = f"{len(media.existing_subtitles)} file(s)" if media.existing_subtitles else "None"
            emb_txt = str(len(media.embedded_tracks))

            items = [
                QTableWidgetItem(media.path.name),
                QTableWidgetItem(media.display_title),
                QTableWidgetItem(existing_txt),
                QTableWidgetItem(emb_txt),
                QTableWidgetItem(status),
            ]
            items[0].setToolTip(str(media.path))
            items[3].setTextAlignment(Qt.AlignmentFlag.AlignCenter)

            if status.startswith("OK") or status == "Extracted":
                items[4].setForeground(QColor("#4ade80"))
            elif status.startswith("Skipped") or status == "Has Subs":
                items[4].setForeground(QColor("#60a5fa"))
            elif status.startswith("Failed"):
                items[4].setForeground(QColor("#f87171"))

            for col, item in enumerate(items):
                self.media_table.setItem(row, col, item)

        self.media_table.blockSignals(False)
        self.queue_count_lbl.setText(f"{len(self.media_files)} file(s)")
        if reselect_row >= 0:
            self.media_table.selectRow(reselect_row)

    def _selected_media(self) -> MediaFile | None:
        row = self.media_table.currentRow()
        if 0 <= row < len(self.media_files):
            return self.media_files[row]
        return None

    def _clear_details(self) -> None:
        self.selected_title_lbl.setText("Select or drop a video file to begin")
        self.selected_meta_lbl.setText("Hash, release info, and embedded stream summary will appear here.")
        self.btn_open_folder.setEnabled(False)
        self.btn_auto_one.setEnabled(False)
        self.btn_search.setEnabled(False)
        self.cand_table.setRowCount(0)
        self.emb_table.setRowCount(0)
        self.preview_box.clear()
        self.tabs.setTabText(0, "Online Candidates (0)")
        self.tabs.setTabText(1, "Embedded Tracks (0)")
        self.tool_sub_combo.clear()
        self.tool_preview_box.clear()
        self.btn_preview.setEnabled(False)
        self.btn_download.setEnabled(False)
        self.btn_extract_srt.setEnabled(False)
        self.btn_extract_raw.setEnabled(False)

    def _on_media_selected(self) -> None:
        media = self._selected_media()
        if media is None:
            self._clear_details()
            return

        self.selected_title_lbl.setText(media.display_title)
        size_mb = media.file_size / (1024 * 1024)
        meta_parts = [
            f"Type: {media.media_type}",
            f"Size: {size_mb:.1f} MB",
            f"Hash: {media.movie_hash or 'N/A'}",
        ]
        if media.release_group:
            meta_parts.append(f"Group: {media.release_group}")
        if media.resolution:
            meta_parts.append(f"Res: {media.resolution}")
        if media.source:
            meta_parts.append(f"Source: {media.source}")
        if media.existing_subtitles:
            meta_parts.append("Existing: " + ", ".join(p.name for p in media.existing_subtitles[:3]))
        self.selected_meta_lbl.setText("  |  ".join(meta_parts))

        self.btn_open_folder.setEnabled(True)
        self.btn_auto_one.setEnabled(True)
        self.btn_search.setEnabled(True)
        self.query_input.clear()
        self.preview_box.clear()

        cached = self.candidates_cache.get(media.path, [])
        self._populate_candidates(cached)
        self._populate_embedded_tracks(media)
        self._populate_tool_subtitles(media)

    def _populate_candidates(self, candidates: list[SubtitleCandidate]) -> None:
        self.current_candidates = candidates
        self.cand_table.setRowCount(len(candidates))
        self.tabs.setTabText(0, f"Online Candidates ({len(candidates)})")
        self.btn_preview.setEnabled(False)
        self.btn_download.setEnabled(False)

        for row, cand in enumerate(candidates):
            score_item = QTableWidgetItem(f"{cand.confidence_pct}%")
            score_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if cand.hash_matched or cand.confidence_pct >= 75:
                score_item.setForeground(QColor("#4ade80"))
            elif cand.confidence_pct >= 45:
                score_item.setForeground(QColor("#facc15"))
            else:
                score_item.setForeground(QColor("#94a3b8"))

            flags = cand.summary_flags or "-"
            reasons = ", ".join(cand.matches) if cand.matches else "-"

            row_items = [
                score_item,
                QTableWidgetItem(cand.language.upper()),
                QTableWidgetItem(cand.provider),
                QTableWidgetItem(cand.release_name),
                QTableWidgetItem(flags),
                QTableWidgetItem(reasons),
            ]
            row_items[3].setToolTip(cand.file_name or cand.release_name)
            for col, item in enumerate(row_items):
                self.cand_table.setItem(row, col, item)

        if candidates:
            self.cand_info_lbl.setText(f"Found {len(candidates)} candidate(s) ranked by sync match.")
            self.cand_table.selectRow(0)
        else:
            self.cand_info_lbl.setText("Click 'Search Subtitles' to fetch online candidates.")

    def _populate_embedded_tracks(self, media: MediaFile) -> None:
        tracks = media.embedded_tracks
        self.emb_table.setRowCount(len(tracks))
        self.tabs.setTabText(1, f"Embedded Tracks ({len(tracks)})")
        self.btn_extract_srt.setEnabled(False)
        self.btn_extract_raw.setEnabled(False)

        for row, tr in enumerate(tracks):
            flags: list[str] = ["Text -> SRT" if tr.is_text_based else "Bitmap"]
            if tr.is_default:
                flags.append("DEFAULT")
            if tr.is_forced:
                flags.append("FORCED")

            items = [
                QTableWidgetItem(f"#{tr.subtitle_index + 1} (s:{tr.stream_index})"),
                QTableWidgetItem(tr.language.upper()),
                QTableWidgetItem(tr.codec_name),
                QTableWidgetItem(tr.title or "-"),
                QTableWidgetItem(" · ".join(flags)),
            ]
            for col, item in enumerate(items):
                self.emb_table.setItem(row, col, item)

        if tracks:
            self.emb_banner.setText(
                f"Detected {len(tracks)} embedded subtitle track(s). Select a track to extract via FFmpeg."
            )
            self.emb_table.selectRow(0)
        else:
            ffmpeg_ok, ffprobe_ok = has_ffmpeg()
            if not ffmpeg_ok or not ffprobe_ok:
                self.emb_banner.setText(
                    "FFmpeg/FFprobe not found — embedded track extraction is unavailable (online subtitle search & download still work). "
                    "Install FFmpeg via 'winget install Gyan.FFmpeg.Essentials' or run Repair-Dependencies.bat."
                )
            else:
                self.emb_banner.setText("No embedded subtitle tracks detected inside this file.")

    # --- Actions ---
    def _on_quick_lang_changed(self) -> None:
        langs = self._active_languages()
        self.status_bar.showMessage(f"Active search language(s): {', '.join(langs)}")

    def _on_open_media_folder(self) -> None:
        media = self._selected_media()
        if not media or not media.path.exists():
            return
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(media.path)])
        else:
            QMessageBox.information(self, "File Location", str(media.path.parent))

    def _on_search_selected(self) -> None:
        media = self._selected_media()
        if media is None:
            return
        langs = self._active_languages()
        query_override = self.query_input.text().strip() or None

        def _search() -> tuple[list[SubtitleCandidate], list[str]]:
            return self.engine.search_subtitles(media, languages=langs, query_override=query_override)

        def _done(result: tuple[list[SubtitleCandidate], list[str]]) -> None:
            cands, warnings = result
            self.candidates_cache[media.path] = cands
            if self._selected_media() and self._selected_media().path == media.path:
                self._populate_candidates(cands)
                self.tabs.setCurrentIndex(0)
            for w in warnings:
                self._append_log(f"[WARN] {w}")
            self._append_log(f"Search '{media.display_title}': {len(cands)} candidate(s) found.")
            self.status_bar.showMessage(f"Found {len(cands)} subtitle candidate(s) for {media.path.name}.")

        self._run_async(_search, _done, f"Searching providers for {media.display_title}...")

    def _selected_candidate(self) -> SubtitleCandidate | None:
        row = self.cand_table.currentRow()
        if 0 <= row < len(self.current_candidates):
            return self.current_candidates[row]
        return None

    def _on_candidate_selected(self) -> None:
        cand = self._selected_candidate()
        has_sel = cand is not None
        self.btn_preview.setEnabled(has_sel)
        self.btn_download.setEnabled(has_sel)
        if cand and cand.cached_content is not None:
            from subfetch.subtitles import format_subtitle_preview

            self.preview_box.setPlainText(format_subtitle_preview(cand.cached_content))

    def _on_preview_candidate(self) -> None:
        cand = self._selected_candidate()
        if cand is None:
            return

        def _preview() -> str:
            return self.engine.preview_candidate(cand, max_cues=20)

        def _done(text: str) -> None:
            if self._selected_candidate() is cand:
                self.preview_box.setPlainText(text)
            self.status_bar.showMessage(f"Preview loaded for {cand.release_name}")

        self._run_async(_preview, _done, f"Fetching preview from {cand.provider}...")

    def _on_download_candidate(self) -> None:
        media = self._selected_media()
        cand = self._selected_candidate()
        if media is None or cand is None:
            return

        def _dl() -> DownloadResult:
            return self.engine.download_candidate(media, cand)

        def _done(res: DownloadResult) -> None:
            if res.success:
                self.media_statuses[media.path] = f"OK ({res.provider})"
                self._append_log(f"[OK] Saved {res.subtitle_path}")
                self.status_bar.showMessage(f"Saved: {res.subtitle_path.name}")
            else:
                self.media_statuses[media.path] = "Failed"
                self._append_log(f"[FAILED] {media.path.name}: {res.message}")
                QMessageBox.warning(self, "Download Failed", res.message)
            self._refresh_media_table()
            if self._selected_media() and self._selected_media().path == media.path:
                self._on_media_selected()

        self._run_async(_dl, _done, f"Downloading subtitle from {cand.provider}...")

    def _selected_embedded_track(self) -> EmbeddedTrack | None:
        media = self._selected_media()
        row = self.emb_table.currentRow()
        if media and 0 <= row < len(media.embedded_tracks):
            return media.embedded_tracks[row]
        return None

    def _on_embedded_selected(self) -> None:
        tr = self._selected_embedded_track()
        self.btn_extract_srt.setEnabled(tr is not None and tr.is_text_based)
        self.btn_extract_raw.setEnabled(tr is not None)

    def _on_extract_selected(self, convert_to_srt: bool = True) -> None:
        media = self._selected_media()
        tr = self._selected_embedded_track()
        if media is None or tr is None:
            return

        def _extract() -> DownloadResult:
            return self.engine.extract_track(media, tr, convert_to_srt=convert_to_srt)

        def _done(res: DownloadResult) -> None:
            if res.success:
                self.media_statuses[media.path] = "Extracted"
                self._append_log(f"[EXTRACTED] {res.subtitle_path}")
                self.status_bar.showMessage(f"Extracted: {res.subtitle_path.name}")
            else:
                self._append_log(f"[FAILED] {res.message}")
                QMessageBox.warning(self, "Extraction Failed", res.message)
            self._refresh_media_table()
            if self._selected_media() and self._selected_media().path == media.path:
                self._on_media_selected()

        self._run_async(_extract, _done, f"Extracting embedded track #{tr.subtitle_index + 1}...")

    def _on_auto_match_selected(self) -> None:
        media = self._selected_media()
        if media is None:
            return
        langs = self._active_languages()

        def _auto() -> DownloadResult:
            return self.engine.auto_process(media, languages=langs, overwrite=True)

        def _done(res: DownloadResult) -> None:
            self._apply_auto_result(res)
            self._refresh_media_table()
            if self._selected_media() and self._selected_media().path == media.path:
                self._on_media_selected()

        self._run_async(_auto, _done, f"Auto-matching {media.path.name}...")

    def _on_auto_match_all(self) -> None:
        if not self.media_files:
            QMessageBox.information(self, "Empty Queue", "Add video files or a folder first.")
            return

        langs = self._active_languages()
        snapshot = list(self.media_files)
        worker_ref: list[FunctionWorker] = []

        def _batch() -> list[DownloadResult]:
            total = len(snapshot)
            results: list[DownloadResult] = []
            for idx, m in enumerate(snapshot, start=1):
                res = self.engine.auto_process(m, languages=langs, overwrite=False)
                results.append(res)
                if worker_ref:
                    worker_ref[0].signals.progress.emit(idx, total, res)
            return results

        def _on_progress(idx: int, total: int, res: DownloadResult) -> None:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(idx)
            self._apply_auto_result(res)
            self._refresh_media_table()
            self.status_bar.showMessage(f"Processed {idx}/{total}: {res.media_path.name}")

        def _done(results: list[DownloadResult]) -> None:
            ok = sum(1 for r in results if r.success)
            self.status_bar.showMessage(f"Batch complete: {ok}/{len(results)} succeeded.")
            if self._selected_media():
                self._on_media_selected()

        worker = FunctionWorker(_batch)
        worker_ref.append(worker)
        worker.signals.progress.connect(_on_progress)
        self._active_workers.add(worker)
        self._set_busy(1, "Running batch auto-match...")
        self.progress_bar.setRange(0, len(snapshot))
        self.progress_bar.setValue(0)

        def _cleanup_done(res: list[DownloadResult]) -> None:
            self._active_workers.discard(worker)
            self._set_busy(-1)
            _done(res)

        def _cleanup_err(err: str) -> None:
            self._active_workers.discard(worker)
            self._set_busy(-1, f"Batch error: {err}")
            self._append_log(f"[ERROR] {err}")

        worker.signals.finished.connect(_cleanup_done)
        worker.signals.error.connect(_cleanup_err)
        self.thread_pool.start(worker)

    def _apply_auto_result(self, res: DownloadResult) -> None:
        if res.source_kind == "skipped":
            self.media_statuses[res.media_path] = "Skipped"
            self._append_log(f"[SKIP] {res.media_path.name}: {res.message}")
        elif res.success:
            tag = "Extracted" if res.source_kind == "embedded" else f"OK ({res.provider})"
            self.media_statuses[res.media_path] = tag
            out_name = res.subtitle_path.name if res.subtitle_path else ""
            self._append_log(f"[OK] {res.media_path.name} -> {out_name} ({res.message})")
        else:
            self.media_statuses[res.media_path] = "Failed"
            self._append_log(f"[FAILED] {res.media_path.name}: {res.message}")

    def _on_open_settings(self) -> None:
        dlg = SettingsDialog(self.config, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.config = dlg.to_config()
            save_config(self.config)
            self.engine.config = self.config
            self._sync_lang_combo()
            self._append_log("Settings saved.")
            self.status_bar.showMessage("Configuration updated.")

    def _on_check_updates(self) -> None:
        def _check() -> dict[str, object]:
            return check_for_updates()

        def _done(info: dict[str, object]) -> None:
            if info.get("update_available"):
                ans = QMessageBox.question(
                    self,
                    "Update Available",
                    f"SubFetch v{info['latest']} is available (you are running v{info['current']}).\n\n"
                    "Open the GitHub Releases page now?",
                )
                if ans == QMessageBox.StandardButton.Yes:
                    QDesktopServices.openUrl(QUrl(str(info["url"])))
            else:
                QMessageBox.information(
                    self,
                    "Up to Date",
                    f"You are running the latest version (SubFetch v{info['current']}).",
                )

        self._run_async(_check, _done, "Checking GitHub for updates...")

    # --- Subtitle Tools Tab ---
    def _populate_tool_subtitles(self, media: MediaFile) -> None:
        self.tool_sub_combo.blockSignals(True)
        self.tool_sub_combo.clear()
        for sub_path in media.existing_subtitles:
            self.tool_sub_combo.addItem(sub_path.name, str(sub_path))
        self.tool_sub_combo.blockSignals(False)
        if media.existing_subtitles:
            self.tool_sub_combo.setCurrentIndex(0)
            self._on_tool_reload_preview()
        else:
            self.tool_preview_box.clear()

    def _current_tool_subtitle(self) -> Path | None:
        data = self.tool_sub_combo.currentData()
        if data:
            p = Path(str(data))
            if p.exists():
                return p
        return None

    def _on_tool_sub_changed(self) -> None:
        self._on_tool_reload_preview()

    def _on_tool_browse(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Subtitle File",
            "",
            "Subtitle Files (*.srt *.ass *.ssa *.vtt);;All Files (*.*)",
        )
        if not path_str:
            return
        p = Path(path_str)
        existing_idx = self.tool_sub_combo.findData(str(p))
        if existing_idx < 0:
            self.tool_sub_combo.addItem(p.name, str(p))
            existing_idx = self.tool_sub_combo.count() - 1
        self.tool_sub_combo.setCurrentIndex(existing_idx)
        self._on_tool_reload_preview()

    def _on_tool_reload_preview(self) -> None:
        sub = self._current_tool_subtitle()
        if sub is None:
            self.tool_preview_box.clear()
            return
        try:
            self.tool_preview_box.setPlainText(format_subtitle_preview(sub.read_bytes(), max_cues=24))
        except Exception as exc:
            self.tool_preview_box.setPlainText(f"Could not read subtitle: {exc}")

    def _parse_optional_fps(self, combo: QComboBox) -> float | None:
        val = combo.currentText().strip()
        if val == "Keep":
            return None
        try:
            return float(val)
        except ValueError:
            return None

    def _save_tool_bytes(self, target: Path, content: bytes) -> None:
        if self.config.backup_existing and target.exists():
            backup_existing_file(target)
        target.write_bytes(content)
        media = self._selected_media()
        if media is not None:
            media.existing_subtitles = find_existing_subtitles(media.path)
            self._refresh_media_table()

    def _on_apply_sync(self, *, save: bool) -> None:
        sub = self._current_tool_subtitle()
        if sub is None:
            QMessageBox.information(self, "No Subtitle Selected", "Select or browse for a subtitle file first.")
            return
        shift_ms = self.spin_shift_ms.value()
        from_fps = self._parse_optional_fps(self.combo_from_fps)
        to_fps = self._parse_optional_fps(self.combo_to_fps)
        if shift_ms == 0 and not (from_fps and to_fps):
            QMessageBox.information(self, "Nothing to Shift", "Set a non-zero millisecond shift or both From/To FPS.")
            return
        try:
            updated = shift_subtitle_timing(sub.read_bytes(), shift_ms=shift_ms, from_fps=from_fps, to_fps=to_fps)
            self.tool_preview_box.setPlainText(format_subtitle_preview(updated, max_cues=24))
            if save:
                self._save_tool_bytes(sub, updated)
                self._append_log(f"[SYNC] Updated {sub.name} (shift={shift_ms}ms)")
                self.status_bar.showMessage(f"Saved resynced subtitle: {sub.name}")
            else:
                self.status_bar.showMessage("Showing resync preview (not saved yet).")
        except Exception as exc:
            QMessageBox.warning(self, "Sync Failed", str(exc))

    def _on_clean_subtitle(self) -> None:
        sub = self._current_tool_subtitle()
        if sub is None:
            QMessageBox.information(self, "No Subtitle Selected", "Select or browse for a subtitle file first.")
            return
        try:
            cleaned, removed = clean_subtitle_text(
                sub.read_bytes(),
                strip_ads=self.cb_strip_ads.isChecked(),
                strip_sdh=self.cb_strip_sdh.isChecked(),
                fix_overlaps=self.cb_fix_overlaps.isChecked(),
            )
            self._save_tool_bytes(sub, cleaned)
            self.tool_preview_box.setPlainText(format_subtitle_preview(cleaned, max_cues=24))
            self._append_log(f"[CLEAN] {sub.name}: removed {removed} cue(s)")
            self.status_bar.showMessage(f"Cleaned {sub.name} (removed {removed} cue(s)).")
        except Exception as exc:
            QMessageBox.warning(self, "Clean Failed", str(exc))

    def _on_convert_subtitle(self) -> None:
        sub = self._current_tool_subtitle()
        if sub is None:
            QMessageBox.information(self, "No Subtitle Selected", "Select or browse for a subtitle file first.")
            return
        fmt = self.combo_convert_fmt.currentText().strip()
        try:
            converted = convert_subtitle_format(sub.read_bytes(), fmt)
            dest = sub.with_suffix(f".{fmt}")
            if dest == sub:
                dest = sub.with_name(f"{sub.stem}.converted.{fmt}")
            self._save_tool_bytes(dest, converted)
            self._append_log(f"[CONVERT] Saved {dest.name}")
            self.status_bar.showMessage(f"Converted to {dest.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Convert Failed", str(exc))

    def _on_merge_bilingual(self) -> None:
        top_sub = self._current_tool_subtitle()
        if top_sub is None:
            QMessageBox.information(self, "No Subtitle Selected", "Select or browse for the primary (top) subtitle first.")
            return
        second_str, _ = QFileDialog.getOpenFileName(
            self,
            "Select Secondary (Bottom) Subtitle File",
            str(top_sub.parent),
            "Subtitle Files (*.srt *.ass *.ssa *.vtt);;All Files (*.*)",
        )
        if not second_str:
            return
        try:
            merged = merge_bilingual_subtitles(top_sub.read_bytes(), Path(second_str).read_bytes())
            dest = top_sub.with_name(f"{top_sub.stem}.bilingual.srt")
            self._save_tool_bytes(dest, merged)
            self.tool_preview_box.setPlainText(format_subtitle_preview(merged, max_cues=24))
            self._append_log(f"[MERGE] Saved {dest.name}")
            self.status_bar.showMessage(f"Created bilingual subtitle: {dest.name}")
        except Exception as exc:
            QMessageBox.warning(self, "Merge Failed", str(exc))

    def _on_mux_subtitle(self) -> None:
        media = self._selected_media()
        sub = self._current_tool_subtitle()
        if media is None or sub is None:
            QMessageBox.information(self, "Selection Required", "Select a video in the queue and a subtitle file.")
            return
        langs = self._active_languages()
        lang = langs[0] if langs else "en"

        def _mux() -> Path:
            return mux_subtitle_into_video(media.path, sub, language=lang)

        def _done(dest: Path) -> None:
            self._append_log(f"[MUX] Embedded {sub.name} into {dest.name}")
            self.status_bar.showMessage(f"Muxed video saved: {dest.name}")
            QMessageBox.information(self, "Mux Complete", f"Saved muxed video:\n{dest}")

        self._run_async(_mux, _done, f"Muxing {sub.name} into {media.path.name}...")


def _resolve_icon_path() -> Path | None:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / "subfetch.ico")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir / "assets" / "subfetch.ico", exe_dir / "_internal" / "assets" / "subfetch.ico"])
    prefix_dir = Path(sys.prefix).resolve()
    candidates.extend(
        [
            prefix_dir.parent / "assets" / "subfetch.ico",
            Path(__file__).resolve().parents[2] / "assets" / "subfetch.ico",
        ]
    )
    for p in candidates:
        if p.is_file():
            return p
    return None


def main(argv: list[str] | None = None) -> int:
    """Launch the SubFetch Desktop GUI."""
    args = list(sys.argv[1:] if argv is None else argv)
    initial_paths = [Path(p) for p in args if Path(p).exists()]

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("SubFetch")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLESHEET)

    icon_path = _resolve_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    win = MainWindow(initial_paths=initial_paths)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
