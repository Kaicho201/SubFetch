"""Media scanning, metadata parsing, OpenSubtitles hashing, and FFmpeg track extraction."""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path
from typing import Iterable

from guessit import guessit

from subfetch.config import normalize_lang_code, to_alpha3
from subfetch.models import AppConfig, EmbeddedTrack, MediaFile

VIDEO_EXTENSIONS = {
    ".mkv",
    ".mp4",
    ".avi",
    ".mov",
    ".m4v",
    ".wmv",
    ".flv",
    ".webm",
    ".ts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".vob",
    ".ogm",
}

SUBTITLE_EXTENSIONS = {
    ".srt",
    ".ass",
    ".ssa",
    ".vtt",
    ".sub",
    ".idx",
    ".sup",
}

TEXT_SUBTITLE_CODECS = {
    "subrip",
    "srt",
    "ass",
    "ssa",
    "mov_text",
    "webvtt",
    "text",
    "tx3g",
    "subviewer",
    "subviewer1",
    "microdvd",
    "jacosub",
    "mpl2",
    "realtext",
    "sami",
    "stl",
    "vplayer",
}

BITMAP_CODEC_EXTENSIONS = {
    "hdmv_pgs_subtitle": ".sup",
    "pgssub": ".sup",
    "dvd_subtitle": ".sub",
    "dvdsub": ".sub",
    "dvb_subtitle": ".sub",
    "xsub": ".sub",
}


def compute_opensubtitles_hash(path: Path) -> str | None:
    """Compute the standard 64-bit OpenSubtitles movie hash (16 hex chars).

    Returns None if the file is smaller than 128 KB or unreadable.
    """
    chunk_size = 65536
    fmt = "<Q"
    step = struct.calcsize(fmt)
    try:
        file_size = path.stat().st_size
        if file_size < chunk_size * 2:
            return None
        hash_val = file_size
        with path.open("rb") as f:
            head = f.read(chunk_size)
            for (value,) in struct.iter_unpack(fmt, head):
                hash_val = (hash_val + value) & 0xFFFFFFFFFFFFFFFF
            f.seek(max(0, file_size - chunk_size))
            tail = f.read(chunk_size)
            for (value,) in struct.iter_unpack(fmt, tail):
                hash_val = (hash_val + value) & 0xFFFFFFFFFFFFFFFF
        return f"{hash_val:016x}"
    except OSError:
        return None


def find_existing_subtitles(video_path: Path) -> list[Path]:
    """Find subtitle files alongside a video matching its base filename."""
    parent = video_path.parent
    if not parent.exists():
        return []
    stem = video_path.stem
    stem_lower = stem.lower()
    matches: list[Path] = []
    try:
        for entry in parent.iterdir():
            if not entry.is_file():
                continue
            if entry.suffix.lower() not in SUBTITLE_EXTENSIONS:
                continue
            entry_stem_lower = entry.stem.lower()
            if entry_stem_lower == stem_lower:
                matches.append(entry)
            elif entry_stem_lower.startswith(stem_lower):
                next_char = entry_stem_lower[len(stem_lower)]
                if next_char in {".", "_", "-"}:
                    matches.append(entry)
    except OSError:
        return []
    return sorted(matches)


def _find_tool_binary(name: str) -> str | None:
    """Locate ffmpeg/ffprobe preferring bundled binaries, then system PATH."""
    exe_name = f"{name}.exe" if os.name == "nt" else name
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend(
            [
                exe_dir / exe_name,
                exe_dir / "ffmpeg" / exe_name,
                exe_dir / "_internal" / "ffmpeg" / exe_name,
            ]
        )
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            mp = Path(meipass)
            candidates.extend([mp / exe_name, mp / "ffmpeg" / exe_name])
    else:
        repo_root = Path(__file__).resolve().parents[2]
        prefix_dir = Path(sys.prefix).resolve()
        candidates.extend(
            [
                repo_root / "vendor" / "ffmpeg" / exe_name,
                prefix_dir / "ffmpeg" / exe_name,
                prefix_dir.parent / "ffmpeg" / exe_name,
            ]
        )

    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return shutil.which(name)


def has_ffmpeg() -> tuple[bool, bool]:
    """Return (ffmpeg_available, ffprobe_available)."""
    return bool(_find_tool_binary("ffmpeg")), bool(_find_tool_binary("ffprobe"))


def probe_media(video_path: Path) -> tuple[float | None, list[EmbeddedTrack]]:
    """Inspect duration and embedded subtitle streams via ffprobe."""
    ffprobe_bin = _find_tool_binary("ffprobe")
    if not ffprobe_bin or not video_path.exists():
        return None, []

    cmd = [
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=creationflags,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None, []
        data = json.loads(proc.stdout)
    except Exception:
        return None, []

    duration: float | None = None
    fmt_duration = (data.get("format") or {}).get("duration")
    if fmt_duration is not None:
        try:
            duration = float(fmt_duration)
        except (TypeError, ValueError):
            duration = None

    tracks: list[EmbeddedTrack] = []
    sub_idx = 0
    for stream in data.get("streams") or []:
        if stream.get("codec_type") != "subtitle":
            continue
        codec_name = str(stream.get("codec_name") or "unknown").lower()
        tags = stream.get("tags") or {}
        raw_lang = str(tags.get("language") or tags.get("LANGUAGE") or "und")
        title = str(tags.get("title") or tags.get("TITLE") or "").strip()
        disposition = stream.get("disposition") or {}
        is_default = bool(disposition.get("default", 0))
        is_forced = bool(disposition.get("forced", 0))
        is_text = codec_name in TEXT_SUBTITLE_CODECS
        target_ext = ".srt" if is_text else BITMAP_CODEC_EXTENSIONS.get(codec_name, ".sub")
        tracks.append(
            EmbeddedTrack(
                stream_index=int(stream.get("index", sub_idx)),
                subtitle_index=sub_idx,
                codec_name=codec_name,
                language=normalize_lang_code(raw_lang),
                title=title,
                is_default=is_default,
                is_forced=is_forced,
                is_text_based=is_text,
                target_extension=target_ext,
            )
        )
        sub_idx += 1

    return duration, tracks


def _join_guessit_value(val: object) -> str | None:
    if val is None:
        return None
    if isinstance(val, list):
        return " ".join(str(x) for x in val) if val else None
    return str(val)


def analyze_media_file(video_path: Path, probe: bool = True) -> MediaFile:
    """Parse filename metadata, compute hash, check existing subs, and probe embedded tracks."""
    resolved = video_path.resolve()
    file_size = resolved.stat().st_size if resolved.exists() else 0
    movie_hash = compute_opensubtitles_hash(resolved) if resolved.exists() else None
    existing_subs = find_existing_subtitles(resolved)

    guess = dict(guessit(str(resolved)))
    raw_type = str(guess.get("type") or "unknown").lower()
    media_type = raw_type if raw_type in {"movie", "episode"} else "unknown"

    title = str(guess.get("title") or resolved.stem).strip()
    year = guess.get("year") if isinstance(guess.get("year"), int) else None
    season = guess.get("season") if isinstance(guess.get("season"), int) else None
    ep_raw = guess.get("episode")
    if isinstance(ep_raw, list) and ep_raw:
        episode = ep_raw[0] if isinstance(ep_raw[0], int) else None
    elif isinstance(ep_raw, int):
        episode = ep_raw
    else:
        episode = None

    if season is not None or episode is not None:
        media_type = "episode"
    elif media_type == "unknown":
        media_type = "movie"

    duration, tracks = probe_media(resolved) if probe else (None, [])

    return MediaFile(
        path=resolved,
        file_size=file_size,
        movie_hash=movie_hash,
        duration_seconds=duration,
        media_type=media_type,
        title=title,
        year=year,
        season=season,
        episode=episode,
        episode_title=_join_guessit_value(guess.get("episode_title")),
        release_group=_join_guessit_value(guess.get("release_group")),
        resolution=_join_guessit_value(guess.get("screen_size")),
        source=_join_guessit_value(guess.get("source")),
        video_codec=_join_guessit_value(guess.get("video_codec")),
        existing_subtitles=existing_subs,
        embedded_tracks=tracks,
        guessit_raw=guess,
    )


def scan_media_paths(
    inputs: Iterable[Path | str],
    recursive: bool = True,
    probe: bool = True,
) -> list[MediaFile]:
    """Scan file paths and folders into MediaFile entries, sorted and deduplicated."""
    discovered: list[Path] = []
    seen: set[Path] = set()

    for item in inputs:
        p = Path(item).expanduser()
        if not p.exists():
            continue
        if p.is_file():
            if p.suffix.lower() in VIDEO_EXTENSIONS:
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    discovered.append(rp)
        elif p.is_dir():
            iterator = p.rglob("*") if recursive else p.glob("*")
            for child in sorted(iterator):
                if child.is_file() and child.suffix.lower() in VIDEO_EXTENSIONS:
                    # Skip tiny sample clips when scanning folders
                    lower_name = child.stem.lower()
                    if "sample" in lower_name and child.stat().st_size < 100 * 1024 * 1024:
                        continue
                    rp = child.resolve()
                    if rp not in seen:
                        seen.add(rp)
                        discovered.append(rp)

    return [analyze_media_file(path, probe=probe) for path in discovered]


def backup_existing_file(path: Path) -> Path | None:
    """Create a `.bak` copy next to `path` if it already exists."""
    if not path.exists() or not path.is_file():
        return None
    backup = path.with_name(f"{path.name}.bak")
    shutil.copy2(path, backup)
    return backup


def find_subtitles_for_language(existing: list[Path], video_stem: str, language: str) -> list[Path]:
    """Filter existing subtitle paths matching a target language (or language-agnostic `<stem>.srt`)."""
    norm_lang = normalize_lang_code(language)
    alpha3 = to_alpha3(norm_lang)
    stem_lower = video_stem.lower()
    matched: list[Path] = []
    for sub in existing:
        remainder = sub.stem.lower()[len(stem_lower) :]
        tokens = [tok for tok in remainder.replace("_", ".").replace("-", ".").split(".") if tok]
        if not tokens:
            matched.append(sub)
            continue
        if norm_lang in tokens or alpha3 in tokens:
            matched.append(sub)
    return matched


def resolve_subtitle_output_path(
    video_path: Path,
    language: str,
    config: AppConfig,
    extension: str = ".srt",
    forced: bool = False,
    hearing_impaired: bool = False,
    force_lang_suffix: bool = False,
) -> Path:
    """Compute the destination subtitle path next to the media file."""
    ext = extension if extension.startswith(".") else f".{extension}"
    norm_lang = normalize_lang_code(language)
    suffix_parts: list[str] = []
    if (config.naming_mode == "video_lang" or force_lang_suffix) and norm_lang and norm_lang != "und":
        suffix_parts.append(norm_lang)
    if forced:
        suffix_parts.append("forced")
    if hearing_impaired:
        suffix_parts.append("sdh")
    middle = ("." + ".".join(suffix_parts)) if suffix_parts else ""
    return video_path.with_name(f"{video_path.stem}{middle}{ext}")


def extract_embedded_track(
    video_path: Path,
    track: EmbeddedTrack,
    output_path: Path | None = None,
    config: AppConfig | None = None,
    convert_to_srt: bool = True,
) -> Path:
    """Extract an embedded subtitle stream from a video file using FFmpeg."""
    ffmpeg_bin = _find_tool_binary("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg was not found in PATH or bundled tools. Install FFmpeg to extract embedded tracks.")
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    cfg = config or AppConfig()
    if track.is_text_based and convert_to_srt:
        ext = ".srt"
        codec_args = ["-c:s", "srt"]
    else:
        ext = track.target_extension
        codec_args = ["-c:s", "copy"]

    dest = output_path or resolve_subtitle_output_path(
        video_path,
        track.language,
        cfg,
        extension=ext,
        forced=track.is_forced,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    if cfg.backup_existing:
        backup_existing_file(dest)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-map",
        f"0:{track.stream_index}",
        *codec_args,
        str(dest),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        creationflags=creationflags,
    )
    if proc.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
        err = proc.stderr.strip() or f"FFmpeg exited with code {proc.returncode}"
        raise RuntimeError(f"Failed to extract embedded track #{track.subtitle_index + 1}: {err}")
    return dest


def mux_subtitle_into_video(
    video_path: Path,
    subtitle_path: Path,
    *,
    language: str = "und",
    title: str = "",
    output_path: Path | None = None,
    replace_original: bool = False,
) -> Path:
    """Mux an external subtitle file into a video container via FFmpeg without re-encoding video/audio."""
    ffmpeg_bin = _find_tool_binary("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("FFmpeg was not found in PATH or bundled tools. Install FFmpeg to mux subtitles.")
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    if not subtitle_path.exists():
        raise FileNotFoundError(f"Subtitle file not found: {subtitle_path}")

    _, existing_tracks = probe_media(video_path)
    new_sub_idx = len(existing_tracks)

    container = (output_path.suffix if output_path else video_path.suffix).lower()
    if container in {".mp4", ".m4v", ".mov"}:
        sub_codec = "mov_text"
    elif container == ".webm":
        sub_codec = "webvtt"
    else:
        sub_codec = "srt"

    if replace_original:
        target = video_path
        temp_out = video_path.with_name(f"{video_path.stem}.subfetch_mux_tmp{video_path.suffix}")
    else:
        target = output_path or video_path.with_name(f"{video_path.stem}.subbed{video_path.suffix}")
        temp_out = target

    temp_out.parent.mkdir(parents=True, exist_ok=True)
    alpha3 = to_alpha3(language)

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-i",
        str(subtitle_path),
        "-map",
        "0",
        "-map",
        "1:0",
        "-c",
        "copy",
        f"-c:s:{new_sub_idx}",
        sub_codec,
    ]
    if alpha3 and alpha3 != "und":
        cmd.extend([f"-metadata:s:s:{new_sub_idx}", f"language={alpha3}"])
    if title.strip():
        cmd.extend([f"-metadata:s:s:{new_sub_idx}", f"title={title.strip()}"])
    cmd.append(str(temp_out))

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        creationflags=creationflags,
    )
    if proc.returncode != 0 or not temp_out.exists() or temp_out.stat().st_size == 0:
        if replace_original and temp_out.exists():
            temp_out.unlink(missing_ok=True)
        err = proc.stderr.strip() or f"FFmpeg exited with code {proc.returncode}"
        raise RuntimeError(f"Failed to mux subtitle into video: {err}")

    if replace_original:
        backup = video_path.with_name(f"{video_path.name}.bak")
        if backup.exists():
            backup.unlink()
        video_path.replace(backup)
        temp_out.replace(target)
    return target
