# SubFetch

Desktop GUI and CLI application for searching, previewing, downloading, and extracting subtitles for downloaded media files.

## Features

- **Desktop GUI (`SubFetch.exe`)**
  - Drag & drop video files or entire folders anywhere on the window
  - Automatic metadata detection (`guessit`), OpenSubtitles 64-bit file hashing, and `ffprobe` embedded track inspection
  - **One-click Auto-Match** for single videos or entire queues (skips files that already have subtitles, downloads best sync match, or extracts embedded tracks as fallback)
  - **Search & Pick** with ranked confidence scores, match reasons (`Exact Hash`, `Release Group`, `Source`, `Resolution`, `SxxExx`), and **Preview Lines** before downloading
  - **Embedded Subtitle Extractor** powered by FFmpeg (extracts text streams to UTF-8 `.srt` or copies native codec streams)
  - Configurable preferred languages, naming format (`movie.en.srt` or `movie.srt`), hearing-impaired filtering, and optional OpenSubtitles.com / SubDL API credentials
- **CLI (`subfetch-cli.exe` / `subfetch` on PATH)**
  - `subfetch download <paths...>`: Auto-match and download subtitles (`-i` for interactive preview & pick)
  - `subfetch search <file-or-title>`: Search, rank, and preview subtitle candidates
  - `subfetch extract <paths...>`: Inspect and extract embedded subtitle streams with FFmpeg
  - `subfetch info <paths...>`: Show parsed metadata, OpenSubtitles hash, existing subtitles, and embedded tracks
  - `subfetch config show` / `subfetch config set`: Manage languages, naming mode, providers, and API keys
  - `subfetch gui`: Launch the desktop GUI

## Windows Installers

- **Offline Standalone Setup (`SubFetch-Setup-0.1.0.exe`)**: Bundles Python, PySide6, all Python packages, and compact FFmpeg Essentials (`ffmpeg.exe` + `ffprobe.exe`) — zero internet or external tools needed during installation.
- **Lightweight Web Setup (`SubFetch-Setup-0.1.0-light.exe`, ~2 MB)**: Detects existing local Python 3.11+ and FFmpeg first, downloads only missing dependencies with retry/mirror/`winget` fallbacks, leaves zero `pip` cache, and includes `Repair-Dependencies.bat` + `DEPENDENCIES_GUIDE.txt` for troubleshooting.

To rebuild from source:
```powershell
# Full offline installer
.\packaging\build_installer.ps1

# Light online-bootstrapping installer
.\packaging\build_light_installer.ps1
```

## Development Usage

```powershell
# Desktop GUI
.\Launch_SubFetch.bat

# CLI examples
.\.venv\Scripts\subfetch.exe download "D:\Movies" -l en
.\.venv\Scripts\subfetch.exe download "D:\Movies\Inception.2010.mkv" -i
.\.venv\Scripts\subfetch.exe search "Breaking Bad S01E01" --preview 1
.\.venv\Scripts\subfetch.exe extract "D:\Movies\Sample.mkv" --list
```

## License, Third-Party Notices & Disclaimer

- SubFetch's source code is licensed under the **MIT License** ([LICENSE](LICENSE)).
- Bundled third-party components—including **FFmpeg Essentials (GPLv3)** in the offline installer, **PySide6 (LGPLv3)**, and **guessit (LGPLv3)**—are governed by their respective licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for attributions and upstream source links.
- **Disclaimer**: SubFetch is a general-purpose local media utility. It does not host, store, or distribute copyrighted video or subtitle files. Users are solely responsible for complying with third-party subtitle provider terms of service and applicable copyright laws in their jurisdiction.
