"""Subtitle decoding, archive extraction, preview formatting, and candidate scoring."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from charset_normalizer import from_bytes
import pysubs2
from guessit import guessit

from subfetch.media import SUBTITLE_EXTENSIONS
from subfetch.models import AppConfig, MediaFile, SubtitleCandidate

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_AD_PATTERNS = (
    re.compile(r"(opensubtitles\.(org|com)|subscene\.com|yifysubtitles|addic7ed\.com|podnapisi\.net)", re.I),
    re.compile(r"(advertise your product|support us and become vip|api\.opensubtitles)", re.I),
    re.compile(r"(synced\s*&?\s*corrected by|subtitles by\s+\w+|captions by\s+\w+)", re.I),
    re.compile(r"(download.*subtitles.*free|osdb\.link)", re.I),
)
_SDH_BRACKETS_RE = re.compile(r"(\[[^\]]*\]|\([^)]*\)|♪[^♪]*♪)")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def _norm_token(value: str | None) -> str:
    if not value:
        return ""
    return _NON_ALNUM_RE.sub("", value.lower())


def decode_subtitle_bytes(raw: bytes) -> tuple[str, str]:
    """Decode raw subtitle bytes into text, returning (text, encoding_name)."""
    if not raw:
        return "", "utf-8"

    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace"), "utf-16"

    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass

    best = from_bytes(raw[:65536]).best()
    if best is not None and best.coherence >= 0.70:
        return str(best), best.encoding

    for fallback in ("cp1252", "latin-1"):
        try:
            return raw.decode(fallback), fallback
        except UnicodeDecodeError:
            pass

    return raw.decode("utf-8", errors="replace"), "utf-8"


def normalize_to_utf8_bytes(raw: bytes) -> tuple[bytes, str]:
    """Normalize subtitle bytes to clean UTF-8 without BOM."""
    text, encoding = decode_subtitle_bytes(raw)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.encode("utf-8"), encoding


def extract_subtitle_from_zip(zip_bytes: bytes, preferred_stem: str = "") -> tuple[bytes, str]:
    """Extract the best subtitle file from a ZIP archive."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        candidates = [
            info
            for info in zf.infolist()
            if not info.is_dir() and Path(info.filename).suffix.lower() in SUBTITLE_EXTENSIONS
        ]
        if not candidates:
            raise ValueError("Archive does not contain any supported subtitle files.")

        def rank(info: zipfile.ZipInfo) -> tuple[int, int, int]:
            name = Path(info.filename).name
            stem_lower = Path(name).stem.lower()
            ext_score = 2 if Path(name).suffix.lower() == ".srt" else 1
            match_score = 1 if preferred_stem and preferred_stem.lower() in stem_lower else 0
            return (match_score, ext_score, info.file_size)

        chosen = max(candidates, key=rank)
        return zf.read(chosen), Path(chosen.filename).name


def _format_ms(ms: int) -> str:
    total_sec, millis = divmod(max(0, ms), 1000)
    hours, rem = divmod(total_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_subtitle_preview(raw_or_text: bytes | str, max_cues: int = 18, max_chars: int = 2400) -> str:
    """Format subtitle content into a readable cue preview."""
    if isinstance(raw_or_text, bytes):
        text, _ = decode_subtitle_bytes(raw_or_text)
    else:
        text = raw_or_text

    if not text.strip():
        return "(Empty subtitle file)"

    try:
        subs = pysubs2.SSAFile.from_string(text)
        lines: list[str] = []
        shown = 0
        for event in subs:
            if event.is_comment:
                continue
            plain = event.plaintext.strip().replace("\n", " / ")
            if not plain:
                continue
            lines.append(f"[{_format_ms(event.start)} -> {_format_ms(event.end)}]  {plain}")
            shown += 1
            if shown >= max_cues:
                break
        if lines:
            total = sum(1 for e in subs if not e.is_comment and e.plaintext.strip())
            if total > shown:
                lines.append(f"\n... ({total - shown} more dialogue cues)")
            return "\n".join(lines)[:max_chars]
    except Exception:
        pass

    raw_lines = text.splitlines()[:40]
    return "\n".join(raw_lines)[:max_chars]


def score_candidate(
    media: MediaFile,
    candidate: SubtitleCandidate,
    config: AppConfig,
    meta_hints: dict | None = None,
) -> SubtitleCandidate:
    """Compute a deterministic relevance/sync confidence score (0-100) for a candidate."""
    hints = meta_hints or {}
    release_text = candidate.release_name or candidate.file_name or ""
    guess_type = "episode" if media.media_type == "episode" else "movie"
    parsed = dict(guessit(release_text, {"type": guess_type})) if release_text else {}

    score = 0
    reasons: list[str] = []

    # 1. Hash match (gold standard for sync)
    if candidate.hash_matched:
        score += 55
        reasons.append("Exact Hash")

    # 2. Title match
    media_title_norm = _norm_token(media.title)
    cand_title = str(hints.get("title") or parsed.get("title") or "")
    cand_title_norm = _norm_token(cand_title)
    if media_title_norm and cand_title_norm:
        if media_title_norm == cand_title_norm:
            score += 18
            reasons.append("Title")
        elif media_title_norm in cand_title_norm or cand_title_norm in media_title_norm:
            score += 12
            reasons.append("Title")
    elif hints.get("imdb_match"):
        score += 18
        reasons.append("IMDb ID")

    # 3. Year or Season/Episode verification
    if media.media_type == "episode":
        cand_season = hints.get("season", parsed.get("season"))
        ep_raw = hints.get("episode", parsed.get("episode"))
        cand_ep = ep_raw[0] if isinstance(ep_raw, list) and ep_raw else ep_raw
        if media.season is not None and media.episode is not None:
            if cand_season == media.season and cand_ep == media.episode:
                score += 20
                reasons.append(f"S{media.season:02d}E{media.episode:02d}")
            elif cand_season is not None and cand_ep is not None:
                score -= 35
    else:
        cand_year = hints.get("year", parsed.get("year"))
        if media.year and isinstance(cand_year, int):
            if cand_year == media.year:
                score += 8
                reasons.append(str(media.year))
            elif abs(cand_year - media.year) > 1:
                score -= 12

    # 4. Release group (crucial for timing alignment)
    cand_group = str(hints.get("release_group") or parsed.get("release_group") or "")
    if media.release_group and cand_group:
        if _norm_token(media.release_group) == _norm_token(cand_group):
            score += 20
            reasons.append(f"Group:{media.release_group}")
        elif _norm_token(media.release_group) in _norm_token(release_text):
            score += 14
            reasons.append(f"Group:{media.release_group}")
    elif media.release_group and _norm_token(media.release_group) in _norm_token(release_text):
        score += 16
        reasons.append(f"Group:{media.release_group}")

    # 5. Source (Blu-ray / Web / HDTV / DVD)
    cand_source = str(hints.get("source") or parsed.get("source") or "")
    if media.source and cand_source and _norm_token(media.source) == _norm_token(cand_source):
        score += 10
        reasons.append(media.source)

    # 6. Resolution (1080p / 720p / 2160p)
    cand_res = str(hints.get("resolution") or parsed.get("screen_size") or "")
    if media.resolution and cand_res and _norm_token(media.resolution) == _norm_token(cand_res):
        score += 7
        reasons.append(media.resolution)

    # 7. Codec (x264 / x265 / HEVC)
    cand_codec = str(parsed.get("video_codec") or "")
    if media.video_codec and cand_codec and _norm_token(media.video_codec) == _norm_token(cand_codec):
        score += 4
        reasons.append(media.video_codec)

    # 8. Popularity / quality signal
    if candidate.download_count:
        if candidate.download_count >= 5000:
            score += 5
        elif candidate.download_count >= 500:
            score += 3
        elif candidate.download_count >= 50:
            score += 1

    # 9. Hearing-impaired preference
    if config.hearing_impaired == "exclude" and candidate.hearing_impaired:
        score -= 20
    elif config.hearing_impaired == "only" and candidate.hearing_impaired:
        score += 10

    # 10. Language priority bonus (earlier in config.languages gets slight tiebreaker)
    if candidate.language in config.languages:
        lang_idx = config.languages.index(candidate.language)
        score += max(0, 5 - lang_idx)

    clamped = max(0, min(100, score))
    candidate.score = score
    candidate.confidence_pct = clamped
    candidate.matches = reasons
    return candidate


def _detect_format_from_text(text: str, default: str = "srt") -> str:
    head = text.lstrip()[:128]
    if head.startswith("[Script Info]"):
        return "ass"
    if head.startswith("WEBVTT"):
        return "vtt"
    return default


def _parse_ssa(raw_or_text: bytes | str) -> tuple[pysubs2.SSAFile, str]:
    text = decode_subtitle_bytes(raw_or_text)[0] if isinstance(raw_or_text, bytes) else raw_or_text
    fmt = _detect_format_from_text(text, default="srt")
    subs = pysubs2.SSAFile.from_string(text)
    return subs, fmt


def _serialize_ssa(subs: pysubs2.SSAFile, fmt: str) -> bytes:
    clean_fmt = fmt.lstrip(".").lower()
    if clean_fmt not in {"srt", "ass", "ssa", "vtt"}:
        raise ValueError(f"Unsupported subtitle output format: {fmt}")
    rendered = subs.to_string(clean_fmt).replace("\r\n", "\n").replace("\r", "\n")
    return rendered.encode("utf-8")


def shift_subtitle_timing(
    raw_or_text: bytes | str,
    *,
    shift_ms: int = 0,
    from_fps: float | None = None,
    to_fps: float | None = None,
    output_format: str | None = None,
) -> bytes:
    """Shift subtitle timestamps and/or transform framerate, returning UTF-8 bytes."""
    subs, detected_fmt = _parse_ssa(raw_or_text)
    if from_fps and to_fps and from_fps > 0 and to_fps > 0 and abs(from_fps - to_fps) > 1e-6:
        subs.transform_framerate(from_fps, to_fps)
    if shift_ms:
        subs.shift(ms=shift_ms)
    for event in subs:
        if event.start < 0:
            event.start = 0
        if event.end < event.start:
            event.end = event.start
    return _serialize_ssa(subs, output_format or detected_fmt)


def clean_subtitle_text(
    raw_or_text: bytes | str,
    *,
    strip_ads: bool = True,
    strip_sdh: bool = False,
    fix_overlaps: bool = True,
    output_format: str | None = None,
) -> tuple[bytes, int]:
    """Remove promo/watermark cues and optional SDH tags, and trim overlapping timestamps."""
    subs, detected_fmt = _parse_ssa(raw_or_text)
    kept_events: list[pysubs2.SSAEvent] = []
    removed = 0

    for event in subs:
        if event.is_comment:
            continue
        plain = event.plaintext.strip()
        if not plain:
            removed += 1
            continue
        if strip_ads and any(pat.search(plain) for pat in _AD_PATTERNS):
            removed += 1
            continue
        if strip_sdh:
            cleaned_lines: list[str] = []
            for line in event.text.split("\\N"):
                stripped = _SDH_BRACKETS_RE.sub("", line)
                stripped = _MULTI_SPACE_RE.sub(" ", stripped).strip(" -:\t")
                if stripped:
                    cleaned_lines.append(stripped)
            if not cleaned_lines:
                removed += 1
                continue
            event.text = "\\N".join(cleaned_lines)
        kept_events.append(event)

    subs.events = kept_events
    if fix_overlaps and len(subs.events) > 1:
        subs.sort()
        for prev, curr in zip(subs.events, subs.events[1:]):
            if prev.end > curr.start:
                prev.end = max(prev.start, curr.start - 10)

    return _serialize_ssa(subs, output_format or detected_fmt), removed


def convert_subtitle_format(raw_or_text: bytes | str, target_format: str) -> bytes:
    """Convert subtitle content cleanly between srt, ass, ssa, and vtt."""
    subs, _ = _parse_ssa(raw_or_text)
    return _serialize_ssa(subs, target_format)


def merge_bilingual_subtitles(
    top_raw_or_text: bytes | str,
    bottom_raw_or_text: bytes | str,
    *,
    tolerance_ms: int = 750,
    output_format: str = "srt",
) -> bytes:
    """Merge two subtitle tracks (primary/top + secondary/bottom) into one bilingual file."""
    top_subs, _ = _parse_ssa(top_raw_or_text)
    bottom_subs, _ = _parse_ssa(bottom_raw_or_text)

    top_events = [e for e in top_subs if not e.is_comment and e.plaintext.strip()]
    bottom_events = [e for e in bottom_subs if not e.is_comment and e.plaintext.strip()]
    top_events.sort(key=lambda e: (e.start, e.end))
    bottom_events.sort(key=lambda e: (e.start, e.end))

    used_bottom: set[int] = set()
    merged = pysubs2.SSAFile()

    for top_ev in top_events:
        matched_texts: list[str] = []
        end_bound = top_ev.end
        for b_idx, bot_ev in enumerate(bottom_events):
            if b_idx in used_bottom:
                continue
            overlaps = bot_ev.start <= top_ev.end and bot_ev.end >= top_ev.start
            nearby = abs(bot_ev.start - top_ev.start) <= tolerance_ms
            if overlaps or nearby:
                used_bottom.add(b_idx)
                matched_texts.append(bot_ev.plaintext.strip())
                end_bound = max(end_bound, bot_ev.end)

        combined_lines = [top_ev.plaintext.strip(), *matched_texts]
        text_joined = "\\N".join(line for line in combined_lines if line)
        merged.append(pysubs2.SSAEvent(start=top_ev.start, end=end_bound, text=text_joined))

    for b_idx, bot_ev in enumerate(bottom_events):
        if b_idx not in used_bottom:
            merged.append(pysubs2.SSAEvent(start=bot_ev.start, end=bot_ev.end, text=bot_ev.plaintext.strip()))

    merged.sort()
    return _serialize_ssa(merged, output_format)
