"""Windowless Windows launcher for SubFetch GUI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"

if VENV_PYTHONW.exists() and Path(sys.executable).resolve() != VENV_PYTHONW.resolve():
    subprocess.Popen([str(VENV_PYTHONW), "-m", "subfetch.gui", *sys.argv[1:]], cwd=str(ROOT))
else:
    sys.path.insert(0, str(ROOT / "src"))
    from subfetch.gui import main

    raise SystemExit(main())
