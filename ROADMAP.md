# SubFetch Weekly Release Tracker (`v0.2.0` – `v0.5.0`)

Scheduled cadence: **Every Monday at 9:00 AM (`Asia/Kolkata`)** — implements, tests, packages, and releases **one** milestone per run.

---

## - [x] v0.2.0 — Subtitle Tools, Multi-Language Batching & Safe Backups (Released 2026-12-30)
- **Safe Overwrite Backups:** Add `backup_existing: bool = True` in `AppConfig` to save `<name>.bak` before replacing an existing `.srt`.
- **GitHub Actions CI & Update Check:** Add `.github/workflows/ci-release.yml` (`pytest` on push/PR; auto-build/release on `v*` tags) plus opt-in `Check for Updates` (`gui.py` / `subfetch update-check`).
- **Multi-Language Batch Auto-Match:** Add `download_all_languages: bool` so `Auto-Match` fetches one best subtitle per selected language (`Movie.en.srt` + `Movie.hi.srt`).
- **Timing Offset & FPS Resync (`subfetch sync` + GUI):** Shift timestamps by `+/- ms` and stretch framerates (`23.976 ↔ 24.000 ↔ 25.000 fps`) via `pysubs2` with live cue preview.
- **Existing Subtitle Viewer, Cleaner & Bilingual Merger:** Preview sidecar `.srt`/`.ass`/`.vtt` files, strip promo/watermark lines or optional `[SDH]` cues, convert `.ass`/`.vtt` ↔ `.srt`, and merge two languages (`subfetch merge`).
- **Mux `.srt` Into Video Container (`subfetch mux` + GUI):** Remux `.srt` into `.mkv`/`.mp4` via `ffmpeg -c copy` (`-c:s srt` / `mov_text`).

## - [ ] v0.3.0 — Expanded Provider Coverage & Metadata Fallback
- **TMDB Metadata Resolver Fallback:** Extend `ImdbResolver` with TMDB search fallback (optional user TMDB API key in Settings) when Cinemeta misses titles.
- **Additional Providers & Diagnostics:** Add **YIFY Subtitles** movie provider plus a `Test Providers` health/latency diagnostic in Settings and `subfetch providers test`.
- **Inline Metadata Override:** Allow overriding detected `Type`, `Title`, `Year`, `Season/Episode`, or `IMDb ID` in the GUI header card before searching.

## - [ ] v0.4.0 — Watch Folder Daemon, System Tray & Portable ZIP
- **Watch Folder (`subfetch watch`):** Monitor configured download/media folders with file-stability polling before hashing and an in-memory/capped skip history.
- **Windows System Tray Mode:** Add `QSystemTrayIcon` minimize-to-tray, Pause/Resume Watcher, Quick Scan Now, and desktop notifications.
- **Portable ZIP Artifact:** Build a clean portable `.zip` release archive alongside `.exe` installers in `packaging/` and CI.

## - [ ] v0.5.0 — Audio Auto-Sync & On-Demand AI Transcription
- **Audio-Based Subtitle Auto-Sync:** Align an out-of-sync `.srt` against the video's speech activity via `ffmpeg` (`subfetch autosync` + GUI button).
- **On-Demand AI Transcription (`faster-whisper`):** Optional user-triggered transcription downloading Whisper models into `%LOCALAPPDATA%\SubFetch\models` with visible disk usage and a **Clear Model Cache** button in Settings.
