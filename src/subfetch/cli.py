"""Typer + Rich CLI for SubFetch."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table

from subfetch import __version__
from subfetch.config import load_config, normalize_lang_code, save_config
from subfetch.engine import SubFetchEngine, check_for_updates
from subfetch.media import analyze_media_file, backup_existing_file, has_ffmpeg, mux_subtitle_into_video
from subfetch.models import AppConfig, EmbeddedTrack, MediaFile, SubtitleCandidate
from subfetch.providers import PROVIDER_METADATA
from subfetch.subtitles import (
    clean_subtitle_text,
    convert_subtitle_format,
    merge_bilingual_subtitles,
    shift_subtitle_timing,
)

app = typer.Typer(
    name="subfetch",
    help="Download, preview, and extract subtitles for your media files.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)
config_app = typer.Typer(help="View or update SubFetch configuration and API keys.")
app.add_typer(config_app, name="config")

console = Console()


def _parse_languages(langs: list[str] | None, cfg: AppConfig) -> list[str]:
    if not langs:
        return list(cfg.languages)
    out: list[str] = []
    for item in langs:
        for part in item.split(","):
            norm = normalize_lang_code(part)
            if norm and norm not in out:
                out.append(norm)
    return out or list(cfg.languages)


def _render_candidates_table(
    media: MediaFile,
    candidates: list[SubtitleCandidate],
    limit: int = 20,
) -> None:
    table = Table(
        title=f"Online Subtitle Candidates — {media.display_title}",
        box=box.ROUNDED,
        show_lines=False,
    )
    table.add_column("#", style="bold cyan", width=4, justify="right")
    table.add_column("Score", width=7, justify="right")
    table.add_column("Lang", width=6)
    table.add_column("Provider", width=16)
    table.add_column("Release / Filename", min_width=34, ratio=3, overflow="fold")
    table.add_column("Match Signals", style="green", min_width=16, ratio=1)

    for idx, cand in enumerate(candidates[:limit], start=1):
        score_style = "bold green" if cand.confidence_pct >= 75 else ("yellow" if cand.confidence_pct >= 45 else "dim")
        flags = f" [{cand.summary_flags}]" if cand.summary_flags else ""
        reasons = ", ".join(cand.matches) if cand.matches else "-"
        table.add_row(
            str(idx),
            f"[{score_style}]{cand.confidence_pct}%[/{score_style}]",
            cand.language.upper(),
            cand.provider,
            f"{cand.release_name}{flags}",
            reasons,
        )
    console.print(table)


def _render_embedded_table(media: MediaFile) -> None:
    if not media.embedded_tracks:
        return
    table = Table(title=f"Embedded Subtitle Tracks — {media.path.name}", box=box.SIMPLE)
    table.add_column("E#", style="bold magenta", width=4)
    table.add_column("Lang", width=6)
    table.add_column("Codec", width=16)
    table.add_column("Title / Flags")
    for idx, track in enumerate(media.embedded_tracks, start=1):
        flags = []
        if track.is_default:
            flags.append("DEFAULT")
        if track.is_forced:
            flags.append("FORCED")
        if not track.is_text_based:
            flags.append("bitmap")
        info = track.title or "-"
        if flags:
            info = f"{info} ({', '.join(flags)})"
        table.add_row(f"e{idx}", track.language.upper(), track.codec_name, info)
    console.print(table)


def _interactive_pick_for_media(
    engine: SubFetchEngine,
    media: MediaFile,
    langs: list[str],
    provider_filter: list[str] | None,
) -> None:
    query_override: str | None = None
    while True:
        with console.status(f"Searching subtitles for [bold]{media.display_title}[/bold]..."):
            candidates, warnings = engine.search_subtitles(
                media,
                languages=langs,
                query_override=query_override,
                provider_filter=provider_filter,
            )

        for w in warnings:
            console.print(f"[yellow]Warning:[/yellow] {w}")

        if candidates:
            _render_candidates_table(media, candidates)
        else:
            console.print("[yellow]No online subtitle candidates found.[/yellow]")

        _render_embedded_table(media)

        console.print(
            "[dim]Commands:[/dim] [bold]<#>[/bold] download  |  [bold]p<#>[/bold] preview  |  "
            "[bold]e<#>[/bold] extract embedded  |  [bold]q <title>[/bold] search custom query  |  [bold]s[/bold] skip"
        )
        choice = Prompt.ask("Select action", default="1" if candidates else "s").strip()
        lower = choice.lower()

        if lower in {"s", "skip", ""}:
            console.print("[dim]Skipped.[/dim]")
            return

        if lower.startswith("q "):
            query_override = choice[2:].strip()
            continue

        if lower.startswith("p") and lower[1:].isdigit():
            idx = int(lower[1:]) - 1
            if 0 <= idx < len(candidates):
                cand = candidates[idx]
                with console.status("Fetching subtitle preview..."):
                    try:
                        preview = engine.preview_candidate(cand)
                        console.print(Panel(preview, title=f"Preview: {cand.release_name}", border_style="cyan"))
                    except Exception as exc:
                        console.print(f"[red]Preview failed:[/red] {exc}")
            else:
                console.print("[red]Invalid candidate number.[/red]")
            continue

        if lower.startswith("e") and lower[1:].isdigit():
            idx = int(lower[1:]) - 1
            if 0 <= idx < len(media.embedded_tracks):
                track = media.embedded_tracks[idx]
                res = engine.extract_track(media, track)
                if res.success:
                    console.print(f"[green]Extracted:[/green] {res.subtitle_path}")
                    return
                console.print(f"[red]Extraction failed:[/red] {res.message}")
            else:
                console.print("[red]Invalid embedded track number.[/red]")
            continue

        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(candidates):
                cand = candidates[idx]
                with console.status(f"Downloading from {cand.provider}..."):
                    res = engine.download_candidate(media, cand)
                if res.success:
                    console.print(f"[green]Saved:[/green] {res.subtitle_path} ({res.message})")
                    return
                console.print(f"[red]Download failed:[/red] {res.message}")
            else:
                console.print("[red]Invalid candidate number.[/red]")
            continue

        console.print("[red]Unrecognized command.[/red]")


@app.command()
def download(
    paths: list[Path] = typer.Argument(..., help="Video files or folders to download subtitles for."),
    lang: Optional[list[str]] = typer.Option(None, "--lang", "-l", help="Language code(s), e.g. -l en -l hi."),
    interactive: bool = typer.Option(False, "--interactive", "-i", help="Preview and choose from candidate matches."),
    overwrite: bool = typer.Option(False, "--overwrite", "-f", help="Download even if subtitles already exist."),
    no_recursive: bool = typer.Option(False, "--no-recursive", help="Do not scan folders recursively."),
    prefer_embedded: bool = typer.Option(False, "--prefer-embedded", help="Extract matching embedded track first."),
    all_langs: bool = typer.Option(False, "--all-langs", "-a", help="Download best subtitle for every specified language."),
    no_backup: bool = typer.Option(False, "--no-backup", help="Do not create .bak backup when overwriting."),
    provider: Optional[list[str]] = typer.Option(None, "--provider", "-p", help="Limit to specific provider(s)."),
    naming: Optional[str] = typer.Option(None, "--naming", help="Filename format: video_lang or video_only."),
) -> None:
    """Scan media files/folders and download matching subtitles."""
    cfg = load_config()
    if naming in {"video_lang", "video_only"}:
        cfg.naming_mode = naming
    if prefer_embedded:
        cfg.prefer_embedded = True
    if all_langs:
        cfg.download_all_languages = True
    if no_backup:
        cfg.backup_existing = False
    if provider:
        cfg.enabled_providers = list(provider)

    langs = _parse_languages(lang, cfg)
    engine = SubFetchEngine(config=cfg)

    with console.status("Scanning media files..."):
        media_files = engine.scan(paths, recursive=not no_recursive, probe=True)

    if not media_files:
        console.print("[yellow]No supported video files found.[/yellow]")
        raise typer.Exit(code=1)

    console.print(f"Found [bold]{len(media_files)}[/bold] video file(s). Target languages: [cyan]{', '.join(langs)}[/cyan]")

    if interactive:
        for media in media_files:
            console.rule(f"[bold]{media.path.name}[/bold]")
            if cfg.skip_existing and not overwrite and media.has_subtitles:
                console.print(f"[dim]Already has: {', '.join(p.name for p in media.existing_subtitles)}[/dim]")
                if Prompt.ask("Skip this file?", choices=["y", "n"], default="y") == "y":
                    continue
            _interactive_pick_for_media(engine, media, langs, provider)
        return

    results_table = Table(title="Subtitle Download Summary", box=box.ROUNDED)
    results_table.add_column("Media File", overflow="fold")
    results_table.add_column("Status", width=11)
    results_table.add_column("Source", width=16)
    results_table.add_column("Output / Details", overflow="fold")

    success_count = 0
    for media in media_files:
        with console.status(f"Processing [bold]{media.path.name}[/bold]..."):
            res = engine.auto_process(media, languages=langs, overwrite=overwrite)
        if res.success:
            success_count += 1
        status_markup = (
            "[cyan]SKIPPED[/cyan]"
            if res.source_kind == "skipped"
            else ("[bold green]OK[/bold green]" if res.success else "[bold red]FAILED[/bold red]")
        )
        detail = str(res.subtitle_path.name) if res.subtitle_path else res.message
        if res.success and res.source_kind != "skipped" and res.subtitle_path:
            names = ", ".join(p.name for p in res.saved_paths) if len(res.saved_paths) > 1 else res.subtitle_path.name
            detail = f"{names} — {res.message}"
        results_table.add_row(media.path.name, status_markup, res.provider or res.source_kind, detail)

    console.print(results_table)
    console.print(f"Completed: [bold]{success_count}/{len(media_files)}[/bold] succeeded.")


@app.command()
def search(
    target: str = typer.Argument(..., help="Video file path OR search title (e.g. 'Inception 2010')."),
    lang: Optional[list[str]] = typer.Option(None, "--lang", "-l", help="Language code(s), e.g. -l en."),
    query: Optional[str] = typer.Option(None, "--query", "-q", help="Override search title."),
    limit: int = typer.Option(20, "--limit", "-n", help="Max candidates to show."),
    preview: Optional[int] = typer.Option(None, "--preview", help="Preview candidate number # from results."),
    pick: bool = typer.Option(False, "--pick", "-i", help="Interactively pick and download (when target is a file)."),
) -> None:
    """Search online subtitle databases for a media file or title string."""
    cfg = load_config()
    langs = _parse_languages(lang, cfg)
    engine = SubFetchEngine(config=cfg)

    target_path = Path(target)
    is_real_file = target_path.exists() and target_path.is_file()
    if is_real_file:
        media = analyze_media_file(target_path, probe=True)
    else:
        media = analyze_media_file(Path(f"{target}.mkv"), probe=False)

    if is_real_file and pick:
        _interactive_pick_for_media(engine, media, langs, None)
        return

    with console.status(f"Searching subtitles for [bold]{query or media.display_title}[/bold]..."):
        candidates, warnings = engine.search_subtitles(media, languages=langs, query_override=query)

    for w in warnings:
        console.print(f"[yellow]Warning:[/yellow] {w}")

    if not candidates:
        console.print("[yellow]No subtitle candidates found.[/yellow]")
        raise typer.Exit(code=1)

    _render_candidates_table(media, candidates, limit=limit)
    if preview is not None:
        idx = preview - 1
        if 0 <= idx < len(candidates):
            cand = candidates[idx]
            with console.status("Fetching preview..."):
                text = engine.preview_candidate(cand)
            console.print(Panel(text, title=f"Preview #{preview}: {cand.release_name}", border_style="cyan"))
        else:
            console.print("[red]Preview index out of range.[/red]")


@app.command()
def extract(
    paths: list[Path] = typer.Argument(..., help="Video files or folders to inspect/extract embedded tracks from."),
    lang: Optional[list[str]] = typer.Option(None, "--lang", "-l", help="Filter tracks by language code."),
    track_num: Optional[int] = typer.Option(None, "--track", "-t", help="1-based embedded track index to extract."),
    all_tracks: bool = typer.Option(False, "--all", "-a", help="Extract all text-based embedded tracks."),
    list_only: bool = typer.Option(False, "--list", help="Only list embedded tracks without extracting."),
    raw: bool = typer.Option(False, "--raw", help="Keep native subtitle codec instead of converting text tracks to .srt."),
) -> None:
    """Inspect and extract embedded subtitle tracks using FFmpeg."""
    ffmpeg_ok, ffprobe_ok = has_ffmpeg()
    if not ffmpeg_ok or not ffprobe_ok:
        console.print("[red]FFmpeg/FFprobe not found in PATH.[/red] Install FFmpeg to inspect and extract embedded tracks.")
        raise typer.Exit(code=1)

    cfg = load_config()
    engine = SubFetchEngine(config=cfg)
    media_files = engine.scan(paths, recursive=True, probe=True)
    if not media_files:
        console.print("[yellow]No video files found.[/yellow]")
        raise typer.Exit(code=1)

    wanted_langs = {normalize_lang_code(l) for l in _parse_languages(lang, cfg)} if lang else None

    for media in media_files:
        console.rule(f"[bold]{media.path.name}[/bold]")
        if not media.embedded_tracks:
            console.print("[dim]No embedded subtitle streams.[/dim]")
            continue

        _render_embedded_table(media)
        if list_only:
            continue

        selected: list[EmbeddedTrack] = []
        if track_num is not None:
            idx = track_num - 1
            if 0 <= idx < len(media.embedded_tracks):
                selected = [media.embedded_tracks[idx]]
            else:
                console.print(f"[red]Track #{track_num} does not exist.[/red]")
                continue
        elif all_tracks:
            selected = [t for t in media.embedded_tracks if t.is_text_based or raw]
        else:
            # Default: pick best matching text track (or first text track)
            candidates = [
                t
                for t in media.embedded_tracks
                if (t.is_text_based or raw) and (wanted_langs is None or t.language in wanted_langs)
            ]
            if candidates:
                selected = [candidates[0]]

        if not selected:
            console.print("[yellow]No matching extractable track found.[/yellow]")
            continue

        for tr in selected:
            res = engine.extract_track(media, tr, convert_to_srt=not raw)
            if res.success:
                console.print(f"[green]Extracted:[/green] {res.subtitle_path}")
            else:
                console.print(f"[red]Failed:[/red] {res.message}")


@app.command()
def info(
    paths: list[Path] = typer.Argument(..., help="Video files or folders to inspect."),
) -> None:
    """Show parsed metadata, OpenSubtitles hash, existing subtitles, and embedded tracks."""
    engine = SubFetchEngine()
    media_files = engine.scan(paths, recursive=True, probe=True)
    if not media_files:
        console.print("[yellow]No video files found.[/yellow]")
        raise typer.Exit(code=1)

    for media in media_files:
        lines = [
            f"[bold]Path:[/bold] {media.path}",
            f"[bold]Detected:[/bold] {media.display_title} ({media.media_type})",
            f"[bold]Size:[/bold] {media.file_size:,} bytes   [bold]Hash:[/bold] {media.movie_hash or 'N/A'}",
            f"[bold]Release:[/bold] group={media.release_group or '-'}  source={media.source or '-'}  "
            f"res={media.resolution or '-'}  codec={media.video_codec or '-'}",
            f"[bold]Existing Subtitles:[/bold] {', '.join(p.name for p in media.existing_subtitles) or 'None'}",
            f"[bold]Embedded Tracks:[/bold] {len(media.embedded_tracks)}",
        ]
        for tr in media.embedded_tracks:
            lines.append(f"   • {tr.display_label}")
        console.print(Panel("\n".join(lines), title=media.path.name, border_style="blue"))


@config_app.command("show")
def config_show() -> None:
    """Display current settings and provider status."""
    cfg = load_config()
    table = Table(title="SubFetch Configuration", box=box.ROUNDED)
    table.add_column("Setting", style="bold")
    table.add_column("Value")
    table.add_row("Languages", ", ".join(cfg.languages))
    table.add_row("Download All Languages", str(cfg.download_all_languages))
    table.add_row("Naming Mode", cfg.naming_mode)
    table.add_row("Skip Existing", str(cfg.skip_existing))
    table.add_row("Backup Existing (.bak)", str(cfg.backup_existing))
    table.add_row("Hearing Impaired", cfg.hearing_impaired)
    table.add_row("Prefer Embedded", str(cfg.prefer_embedded))
    table.add_row("Enabled Providers", ", ".join(cfg.enabled_providers))
    table.add_row("OpenSubtitles API Key", "***configured***" if cfg.opensubtitles_api_key else "(not set)")
    table.add_row("OpenSubtitles Username", cfg.opensubtitles_username or "(not set)")
    table.add_row("SubDL API Key", "***configured***" if cfg.subdl_api_key else "(not set)")
    console.print(table)


@config_app.command("set")
def config_set(
    lang: Optional[str] = typer.Option(None, "--lang", help="Comma-separated default languages (e.g. en,hi)."),
    all_langs: Optional[bool] = typer.Option(None, "--all-langs/--single-lang", help="Download all preferred languages per file."),
    naming: Optional[str] = typer.Option(None, "--naming", help="video_lang or video_only."),
    skip_existing: Optional[bool] = typer.Option(None, "--skip-existing/--no-skip-existing"),
    backup_existing: Optional[bool] = typer.Option(None, "--backup/--no-backup", help="Create .bak before overwriting."),
    hearing_impaired: Optional[str] = typer.Option(None, "--hi", help="include, exclude, or only."),
    opensubtitles_key: Optional[str] = typer.Option(None, "--opensubtitles-key"),
    opensubtitles_user: Optional[str] = typer.Option(None, "--opensubtitles-user"),
    opensubtitles_pass: Optional[str] = typer.Option(None, "--opensubtitles-pass"),
    subdl_key: Optional[str] = typer.Option(None, "--subdl-key"),
    providers: Optional[str] = typer.Option(None, "--providers", help="Comma-separated provider keys."),
) -> None:
    """Update and save SubFetch settings."""
    cfg = load_config()
    if lang is not None:
        cfg.languages = _parse_languages([lang], cfg)
    if all_langs is not None:
        cfg.download_all_languages = all_langs
    if naming is not None:
        if naming not in {"video_lang", "video_only"}:
            raise typer.BadParameter("naming must be 'video_lang' or 'video_only'")
        cfg.naming_mode = naming
    if skip_existing is not None:
        cfg.skip_existing = skip_existing
    if backup_existing is not None:
        cfg.backup_existing = backup_existing
    if hearing_impaired is not None:
        if hearing_impaired not in {"include", "exclude", "only"}:
            raise typer.BadParameter("--hi must be include, exclude, or only")
        cfg.hearing_impaired = hearing_impaired
    if opensubtitles_key is not None:
        cfg.opensubtitles_api_key = opensubtitles_key.strip()
    if opensubtitles_user is not None:
        cfg.opensubtitles_username = opensubtitles_user.strip()
    if opensubtitles_pass is not None:
        cfg.opensubtitles_password = opensubtitles_pass
    if subdl_key is not None:
        cfg.subdl_api_key = subdl_key.strip()
    if providers is not None:
        valid = set(PROVIDER_METADATA.keys())
        chosen = [p.strip() for p in providers.split(",") if p.strip() in valid]
        if not chosen:
            raise typer.BadParameter(f"Valid providers: {', '.join(sorted(valid))}")
        cfg.enabled_providers = chosen

    saved_path = save_config(cfg)
    console.print(f"[green]Saved configuration to[/green] {saved_path}")


def _write_subtitle_tool_output(source: Path, content: bytes, out: Path | None, backup: bool) -> Path:
    dest = out or source
    dest.parent.mkdir(parents=True, exist_ok=True)
    if backup and dest.exists():
        backup_existing_file(dest)
    dest.write_bytes(content)
    return dest


@app.command()
def sync(
    subtitle: Path = typer.Argument(..., exists=True, dir_okay=False, help="Subtitle file (.srt/.ass/.vtt) to resync."),
    shift_ms: int = typer.Option(0, "--shift-ms", "-s", help="Shift timing in milliseconds (e.g. 1200 or -800)."),
    from_fps: Optional[float] = typer.Option(None, "--from-fps", help="Original framerate (e.g. 23.976)."),
    to_fps: Optional[float] = typer.Option(None, "--to-fps", help="Target framerate (e.g. 25.0)."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path (overwrites in place with .bak if omitted)."),
    no_backup: bool = typer.Option(False, "--no-backup", help="Skip .bak backup when overwriting."),
) -> None:
    """Shift subtitle timestamps or transform framerate."""
    if shift_ms == 0 and not (from_fps and to_fps):
        raise typer.BadParameter("Provide --shift-ms and/or both --from-fps and --to-fps.")
    cfg = load_config()
    raw = subtitle.read_bytes()
    updated = shift_subtitle_timing(raw, shift_ms=shift_ms, from_fps=from_fps, to_fps=to_fps)
    dest = _write_subtitle_tool_output(subtitle, updated, out, backup=cfg.backup_existing and not no_backup)
    console.print(f"[green]Resynced subtitle saved to[/green] {dest}")


@app.command()
def clean(
    subtitle: Path = typer.Argument(..., exists=True, dir_okay=False, help="Subtitle file to clean."),
    strip_sdh: bool = typer.Option(False, "--strip-sdh", help="Remove [SDH] / (sound) tags."),
    strip_ads: bool = typer.Option(True, "--strip-ads/--no-strip-ads", help="Remove promo/watermark cues."),
    fix_overlaps: bool = typer.Option(True, "--fix-overlaps/--no-fix-overlaps", help="Trim overlapping timestamps."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output path (overwrites in place with .bak if omitted)."),
    no_backup: bool = typer.Option(False, "--no-backup", help="Skip .bak backup when overwriting."),
) -> None:
    """Clean promo/watermark lines, SDH tags, and overlapping timestamps."""
    cfg = load_config()
    raw = subtitle.read_bytes()
    cleaned, removed = clean_subtitle_text(
        raw, strip_ads=strip_ads, strip_sdh=strip_sdh, fix_overlaps=fix_overlaps
    )
    dest = _write_subtitle_tool_output(subtitle, cleaned, out, backup=cfg.backup_existing and not no_backup)
    console.print(f"[green]Cleaned subtitle saved to[/green] {dest} (removed {removed} cue(s))")


@app.command()
def convert(
    subtitle: Path = typer.Argument(..., exists=True, dir_okay=False, help="Source subtitle file."),
    to: str = typer.Option("srt", "--to", help="Target format: srt, ass, ssa, or vtt."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output file path."),
) -> None:
    """Convert subtitle files between SRT, ASS, SSA, and VTT."""
    fmt = to.lstrip(".").lower()
    if fmt not in {"srt", "ass", "ssa", "vtt"}:
        raise typer.BadParameter("Supported formats: srt, ass, ssa, vtt")
    dest = out or subtitle.with_suffix(f".{fmt}")
    converted = convert_subtitle_format(subtitle.read_bytes(), fmt)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(converted)
    console.print(f"[green]Converted subtitle saved to[/green] {dest}")


@app.command()
def merge(
    top: Path = typer.Argument(..., exists=True, dir_okay=False, help="Primary subtitle (top lines)."),
    bottom: Path = typer.Argument(..., exists=True, dir_okay=False, help="Secondary subtitle (bottom lines)."),
    tolerance_ms: int = typer.Option(750, "--tolerance-ms", help="Max start-time gap to pair cues."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output bilingual .srt path."),
) -> None:
    """Merge two subtitle files into a bilingual .srt."""
    dest = out or top.with_name(f"{top.stem}.bilingual.srt")
    merged = merge_bilingual_subtitles(top.read_bytes(), bottom.read_bytes(), tolerance_ms=tolerance_ms)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(merged)
    console.print(f"[green]Merged bilingual subtitle saved to[/green] {dest}")


@app.command()
def mux(
    video: Path = typer.Argument(..., exists=True, dir_okay=False, help="Video container (.mkv/.mp4)."),
    subtitle: Path = typer.Argument(..., exists=True, dir_okay=False, help="External subtitle file to embed."),
    lang: str = typer.Option("en", "--lang", "-l", help="Language code for the embedded track."),
    title: str = typer.Option("", "--title", help="Optional track title."),
    out: Optional[Path] = typer.Option(None, "--out", "-o", help="Output video path (defaults to *.subbed.<ext>)."),
    replace: bool = typer.Option(False, "--replace", help="Replace original video (moves original to .bak)."),
) -> None:
    """Embed an external subtitle file into a video container via FFmpeg."""
    try:
        dest = mux_subtitle_into_video(
            video, subtitle, language=lang, title=title, output_path=out, replace_original=replace
        )
        console.print(f"[green]Muxed subtitle into[/green] {dest}")
    except Exception as exc:
        console.print(f"[red]Mux failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc


@app.command("update-check")
def update_check() -> None:
    """Check GitHub Releases for a newer version of SubFetch."""
    try:
        info_dict = check_for_updates()
    except Exception as exc:
        console.print(f"[red]Update check failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if info_dict["update_available"]:
        console.print(
            f"[bold green]Update available:[/bold green] v{info_dict['latest']} "
            f"(current v{info_dict['current']}) -> {info_dict['url']}"
        )
    else:
        console.print(f"[green]You are up to date[/green] (SubFetch v{info_dict['current']}).")


@app.command()
def gui() -> None:
    """Launch the SubFetch Desktop GUI."""
    from subfetch.gui import main as gui_main

    gui_main()


@app.command()
def version() -> None:
    """Show SubFetch version and FFmpeg availability."""
    ffmpeg_ok, ffprobe_ok = has_ffmpeg()
    console.print(f"SubFetch [bold]{__version__}[/bold]")
    console.print(f"FFmpeg: {'available' if ffmpeg_ok else 'missing'} | FFprobe: {'available' if ffprobe_ok else 'missing'}")


if __name__ == "__main__":
    app()
