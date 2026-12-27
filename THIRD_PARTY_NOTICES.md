# Third-Party Notices & License Compliance

SubFetch's own source code (`src/`, `tests/`, `packaging/`) is licensed under the **MIT License** (see `LICENSE`).  
When building or redistributing standalone/binary releases (such as `SubFetch-Setup-0.1.0.exe`), the following third-party components and licenses apply:

---

## 1. Bundled FFmpeg & FFprobe (Offline Installer Only)

- **Component**: FFmpeg Essentials (`ffmpeg.exe`, `ffprobe.exe`, version 9.1, `www.gyan.dev` build)
- **License**: **GNU General Public License v3.0 or later (GPLv3)** (`--enable-gpl --enable-version3`)
- **Upstream Source Code**:
  - FFmpeg official source releases: https://ffmpeg.org/download.html
  - Gyan.dev Windows build packages & source references: https://www.gyan.dev/ffmpeg/builds/
  - GPLv3 full license text: https://www.gnu.org/licenses/gpl-3.0.txt
- **Notes**: SubFetch invokes `ffmpeg` and `ffprobe` strictly as separate external executables (`subprocess.run`). If you redistribute `SubFetch-Setup-0.1.0.exe` (which aggregates these FFmpeg binaries inside the installer), you must keep this notice and provide access to the corresponding FFmpeg source code above in accordance with GPLv3 Section 6. The light installer (`SubFetch-Setup-0.1.0-light.exe`) does not bundle FFmpeg binaries.

---

## 2. PySide6 / Qt for Python

- **License**: **GNU Lesser General Public License v3.0 (LGPLv3)** / GPLv2 / GPLv3 / Commercial (The Qt Company)
- **LGPLv3 Full Text**: https://www.gnu.org/licenses/lgpl-3.0.txt
- **Notes**: In standalone builds, Qt/PySide6 shared libraries reside dynamically in `_internal\PySide6\` so users may replace or relink compatible Qt libraries under the terms of the LGPLv3.

---

## 3. Python Packages

| Package | License | Upstream |
| :--- | :--- | :--- |
| `subliminal` | MIT | https://github.com/Diaoul/subliminal |
| `guessit` | LGPL-3.0-or-later | https://github.com/guessit-io/guessit |
| `babelfish` | BSD-3-Clause | https://github.com/Diaoul/babelfish |
| `rebulk` | MIT | https://github.com/Toilal/rebulk |
| `knowit` | MIT | https://github.com/ratoaq2/knowit |
| `trakit` | MIT | https://github.com/ratoaq2/trakit |
| `pymediainfo` | MIT | https://github.com/sbraz/pymediainfo |
| `rich` | MIT | https://github.com/Textualize/rich |
| `typer` | MIT | https://github.com/fastapi/typer |
| `click` | BSD-3-Clause | https://github.com/pallets/click |
| `pydantic` | MIT | https://github.com/pydantic/pydantic |
| `stevedore` | Apache-2.0 | https://opendev.org/openstack/stevedore |
| `requests` | Apache-2.0 | https://github.com/psf/requests |
| `charset-normalizer` | MIT | https://github.com/jawah/charset_normalizer |
| `pysubs2` | MIT | https://github.com/tkarabela/pysubs2 |
| `srt` | MIT | https://github.com/cdown/srt |

---

## 4. Runtime & Build Tools

- **Python**: Python Software Foundation License (https://docs.python.org/3/license.html)
- **Inno Setup**: Inno Setup License (https://jrsoftware.org/files/is/license.txt)
- **PyInstaller**: GPLv2 with special bootloader exception allowing non-GPL applications (https://pyinstaller.org/en/stable/license.html)
