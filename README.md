# SubFetch

A Windows Desktop GUI and CLI application for searching, previewing, downloading, and extracting subtitles for your downloaded movies and TV shows.

![SubFetch Main Window](docs/screenshots/main-window.png)

---

## Key Features

- **Zero-Config Subtitle Search**: Works immediately out of the box with keyless providers (**OpenSubtitles v3**, **BSPlayer Hash**, **Gestdown**, **Podnapisi**, **Subtis**), plus optional **OpenSubtitles.com REST API v1** and **SubDL API v1** support.
- **Exact Hash & Metadata Sync Ranking**: Computes standard 64-bit OpenSubtitles file hashes and parses release details (`guessit`) to rank candidates by **Exact Hash**, **Title**, **Year / SxxExx**, **Release Group**, **Source**, and **Resolution**.
- **Preview Before Saving**: Inspect timestamped dialogue lines in the built-in cue previewer before writing `.srt` files—cached in memory so downloading after previewing never fetches twice.
- **Embedded Subtitle Extractor**: Uses `ffprobe` and `ffmpeg` to inspect and extract subtitle tracks inside `.mkv` / `.mp4` containers to clean UTF-8 `.srt` (or native `.ass` / `.sup` / `.sub`).
- **Desktop GUI + CLI + Explorer Integration**: Drag & drop files/folders onto the window, right-click media/folders in Windows Explorer, or script batch downloads from your terminal.

---

## Installation (Windows)

Download either installer from the [**Releases**](https://github.com/Kaicho201/SubFetch/releases/latest) page:

| Installer | Size | Best For |
| :--- | :---: | :--- |
| **`SubFetch-Setup-0.1.0.exe`** | ~135 MB | **Offline / All-in-One** — bundles Python, PySide6, all dependencies, and FFmpeg Essentials. Works with zero internet during setup. |
| **`SubFetch-Setup-0.1.0-light.exe`** | ~2 MB | **Lightweight Web Setup** — detects local Python 3.11+ and FFmpeg first, downloads only missing dependencies (with mirror/`winget` fallbacks), leaves zero `pip` cache, and includes `Repair-Dependencies.bat`. |

During installation you can optionally enable:
- Desktop & Start Menu shortcuts
- `subfetch` CLI on your user `PATH`
- **"Download Subtitles with SubFetch"** in the Windows Explorer right-click menu for folders and video files (`.mkv`, `.mp4`, `.avi`, `.mov`, `.m4v`, `.webm`)

---

## How to Use

### 1. Desktop GUI (`SubFetch.exe`)

1. **Add Media Files or Folders**
   - Drag and drop video files or entire movie/TV folders anywhere onto the SubFetch window, click **+ Add Videos...** / **+ Add Folder...**, or right-click any video/folder in Windows Explorer and choose **Download Subtitles with SubFetch**.
2. **One-Click Auto-Match**
   - Select your preferred language in the top bar and click **Auto-Match All** (or **Auto-Match Selected** for a single video).
   - SubFetch skips videos that already have matching external subtitles (configurable in Settings), downloads the highest-scoring match next to your video, and falls back to extracting a matching embedded subtitle track if no online match is found.
3. **Manual Search, Preview & Pick**
   - Select any file in the **Media Queue** (left pane) and click **Search Subtitles** (or enter a custom title in the search box for unclear filenames).
   - Review ranked matches by **Score %**, **Provider**, **Flags** (`HASH`, `HI/SDH`, `FORCED`, `fps`), and **Match Signals**.
   - Double-click a candidate or click **Preview Lines** to inspect dialogue timing before clicking **Download Selected**.

### 2. Extract Embedded Subtitles (`Embedded Tracks` Tab)

![SubFetch Embedded Tracks Extractor](docs/screenshots/embedded-tracks.png)

- When a container (`.mkv`, `.mp4`, etc.) has internal subtitle streams, open the **Embedded Tracks** tab to see each track's language, codec (`subrip`, `ass`, `mov_text`, `hdmv_pgs_subtitle`), title, and `DEFAULT` / `FORCED` flags.
- Select a text track and click **Extract as .srt** to save a UTF-8 `.srt` beside your video, or **Extract Native Codec** to copy the raw subtitle stream without conversion.

### 3. Configure Languages, Naming & Optional API Keys (`Settings...`)

![SubFetch Settings Dialog](docs/screenshots/settings-dialog.png)

- **Preferred Languages**: Comma-separated ISO codes (e.g., `en, hi, es`).
- **Subtitle Filename Format**: Save as `Movie.en.srt` (recommended for multi-language) or `Movie.srt`.
- **Hearing Impaired (SDH)**: Choose `Include`, `Exclude`, or `Prefer/Only`.
- **Providers & Optional API Keys**: Leave API keys blank to use keyless providers immediately, or add free keys/credentials for **OpenSubtitles.com REST API** and **SubDL API** for expanded catalogs and higher daily download quotas.

---

### 4. Command-Line Interface (`subfetch`)

If you enabled the `PATH` option during setup (or activated `.venv` in development), run `subfetch` from PowerShell or Command Prompt:

```powershell
# Auto-match & download best subtitles for a file or entire folder
subfetch download "D:\Movies" -l en

# Interactive mode: preview dialogue cues and choose from ranked candidates or embedded tracks
subfetch download "D:\Movies\Inception.2010.mkv" -i

# Search by filename or custom title and preview candidate #1 without saving
subfetch search "Breaking Bad S01E01" --preview 1

# Inspect or extract embedded subtitle tracks via FFmpeg
subfetch extract "D:\Movies\Sample.mkv" --list
subfetch extract "D:\Movies\Sample.mkv" --track 1

# Show parsed metadata, OpenSubtitles 64-bit hash, existing subs, and embedded streams
subfetch info "D:\Movies\Inception.2010.mkv"

# View or update saved settings
subfetch config show
subfetch config set --lang en,hi --naming video_lang

# Launch the Desktop GUI from terminal
subfetch gui
```

---

## Development & Building from Source

Requires **Python 3.11+**, **FFmpeg/FFprobe** (optional, for embedded tracks), and **Inno Setup 6** (for `.exe` installers):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"

# Run GUI / CLI / tests
.\Launch_SubFetch.bat
.\.venv\Scripts\subfetch.exe --help
.\.venv\Scripts\python.exe -m pytest -v

# Build Windows installers -> D:\Subfetch\
.\packaging\build_installer.ps1        # Offline standalone setup (~135 MB)
.\packaging\build_light_installer.ps1  # Light web-bootstrapping setup (~2 MB)
```

---

## License, Third-Party Notices & Disclaimer

- SubFetch's source code is licensed under the **MIT License** ([LICENSE](LICENSE)).
- Bundled third-party components—including **FFmpeg Essentials (GPLv3)** in the offline installer, **PySide6 (LGPLv3)**, and **guessit (LGPLv3)**—are governed by their respective licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attributions and upstream source links.
- **Disclaimer**: SubFetch is a general-purpose local media utility. It does not host, store, or distribute copyrighted video or subtitle files. Users are solely responsible for complying with third-party subtitle provider terms of service and applicable copyright laws in their jurisdiction.
