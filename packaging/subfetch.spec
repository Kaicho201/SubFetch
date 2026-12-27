# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec building both SubFetch.exe (GUI) and subfetch.exe (CLI) in one shared directory."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).resolve().parent
ICON_PATH = str(ROOT / "assets" / "subfetch.ico")

datas = [(ICON_PATH, "assets")]
binaries = []
hiddenimports = [
    "subfetch",
    "subfetch.cli",
    "subfetch.gui",
    "subfetch.engine",
    "subfetch.media",
    "subfetch.providers",
    "subfetch.subtitles",
    "subfetch.config",
    "subfetch.models",
    "dogpile.cache.backends.memory",
    "dogpile.cache.backends.null",
    "subliminal.converters.opensubtitlescom",
    "subliminal.converters.tvsubtitles",
    "subliminal.converters.addic7ed",
    "subliminal.providers.bsplayer",
    "subliminal.providers.gestdown",
    "subliminal.providers.opensubtitlescom",
    "subliminal.providers.podnapisi",
    "subliminal.providers.subtis",
]

for pkg in ("subliminal", "guessit", "rebulk", "babelfish", "trakit", "knowit", "stevedore", "rich"):
    p_datas, p_bins, p_hidden = collect_all(pkg)
    datas += p_datas
    binaries += p_bins
    hiddenimports += p_hidden
    datas += copy_metadata(pkg)

excludes = [
    "tkinter",
    "unittest",
    "pytest",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DAnimation",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtSensors",
    "PySide6.QtBluetooth",
    "PySide6.QtLocation",
    "PySide6.QtPositioning",
    "PySide6.QtSerialPort",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtNetwork",
]

gui_a = Analysis(
    [str(ROOT / "packaging" / "entry_gui.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

cli_a = Analysis(
    [str(ROOT / "packaging" / "entry_cli.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes + ["PySide6"],
    noarchive=False,
    optimize=0,
)

gui_pyz = PYZ(gui_a.pure)
cli_pyz = PYZ(cli_a.pure)

gui_exe = EXE(
    gui_pyz,
    gui_a.scripts,
    [],
    exclude_binaries=True,
    name="SubFetch",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=ICON_PATH,
    contents_directory="_internal",
)

cli_exe = EXE(
    cli_pyz,
    cli_a.scripts,
    [],
    exclude_binaries=True,
    name="subfetch-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    icon=ICON_PATH,
    contents_directory="_internal",
)

coll = COLLECT(
    gui_exe,
    gui_a.binaries,
    gui_a.datas,
    cli_exe,
    cli_a.binaries,
    cli_a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SubFetch",
)
