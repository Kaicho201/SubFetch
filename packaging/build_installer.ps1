<#
.SYNOPSIS
Builds standalone SubFetch executables (PyInstaller) and Windows Setup EXE (Inno Setup)
using compact FFmpeg Essentials by default.
#>
param(
    [switch]$SkipInstaller,
    [switch]$NoBundledFfmpeg,
    [switch]$UseSystemFfmpeg,
    [string]$VenvPath = "",
    [string]$OutputDir = "D:\Subfetch"
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$VerMatch = [regex]::Match((Get-Content (Join-Path $Root "pyproject.toml") -Raw), 'version\s*=\s*"([^"]+)"')
$AppVersion = if ($VerMatch.Success) { $VerMatch.Groups[1].Value } else { "0.2.0" }

$ResolvedVenv = if ($VenvPath) { $VenvPath } else { Join-Path $Root ".venv" }
$Python = Join-Path $ResolvedVenv "Scripts\python.exe"
$PyInstaller = Join-Path $ResolvedVenv "Scripts\pyinstaller.exe"

if (-not (Test-Path $PyInstaller)) {
    throw "PyInstaller not found at $PyInstaller. Install it with: $Python -m pip install pyinstaller"
}

Write-Host "==> Generating application icon..." -ForegroundColor Cyan
& $Python (Join-Path $Root "packaging\make_icon.py")
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

Write-Host "==> Building standalone EXEs with PyInstaller..." -ForegroundColor Cyan
if (Test-Path (Join-Path $Root "build")) { Remove-Item -Recurse -Force (Join-Path $Root "build") }
if (Test-Path (Join-Path $Root "dist\SubFetch")) { Remove-Item -Recurse -Force (Join-Path $Root "dist\SubFetch") }

& $PyInstaller --noconfirm --clean (Join-Path $Root "packaging\subfetch.spec")
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

$DistAppDir = Join-Path $Root "dist\SubFetch"

$BinDir = Join-Path $DistAppDir "bin"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
"@echo off`r`n`"%~dp0..\subfetch-cli.exe`" %*`r`nexit /b %ERRORLEVEL%`r`n" | Set-Content -Path (Join-Path $BinDir "subfetch.cmd") -Encoding ASCII

if (-not $NoBundledFfmpeg) {
    $FfmpegDest = Join-Path $DistAppDir "ffmpeg"
    New-Item -ItemType Directory -Force -Path $FfmpegDest | Out-Null
    $bundled = $false

    if (-not $UseSystemFfmpeg) {
        $ffZip = Join-Path $env:TEMP "subfetch_build_ffmpeg_essentials.zip"
        $ffExtract = Join-Path $env:TEMP "subfetch_build_ffmpeg_extract"
        try {
            Write-Host "==> Downloading compact FFmpeg Essentials for offline bundle..." -ForegroundColor Cyan
            $ProgressPreference = 'SilentlyContinue'
            Invoke-WebRequest -Uri "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip" -OutFile $ffZip -UseBasicParsing -MaximumRedirection 10 -TimeoutSec 120
            if (Test-Path $ffExtract) { Remove-Item -Recurse -Force $ffExtract }
            Expand-Archive -Path $ffZip -DestinationPath $ffExtract -Force
            $binFf = Get-ChildItem -Path $ffExtract -Filter "ffmpeg.exe" -Recurse | Select-Object -First 1
            $binFp = Get-ChildItem -Path $ffExtract -Filter "ffprobe.exe" -Recurse | Select-Object -First 1
            if ($binFf -and $binFp) {
                Copy-Item -Force $binFf.FullName (Join-Path $FfmpegDest "ffmpeg.exe")
                Copy-Item -Force $binFp.FullName (Join-Path $FfmpegDest "ffprobe.exe")
                $bundled = $true
            }
        } catch {
            Write-Warning "Could not fetch FFmpeg Essentials ($($_.Exception.Message)); falling back to local FFmpeg if available."
        } finally {
            Remove-Item -Force $ffZip -ErrorAction SilentlyContinue
            Remove-Item -Recurse -Force $ffExtract -ErrorAction SilentlyContinue
        }
    }

    if (-not $bundled) {
        $FfmpegCmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
        $FfprobeCmd = Get-Command ffprobe -ErrorAction SilentlyContinue
        if ($FfmpegCmd -and $FfprobeCmd) {
            Write-Host "==> Bundling system ffmpeg.exe and ffprobe.exe..." -ForegroundColor Cyan
            Copy-Item -Force $FfmpegCmd.Source (Join-Path $FfmpegDest "ffmpeg.exe")
            Copy-Item -Force $FfprobeCmd.Source (Join-Path $FfmpegDest "ffprobe.exe")
        } else {
            Write-Warning "ffmpeg/ffprobe not found; skipping FFmpeg bundling."
            Remove-Item -Recurse -Force $FfmpegDest -ErrorAction SilentlyContinue
        }
    }
}

if ($SkipInstaller) {
    Write-Host "==> Standalone folder ready: $DistAppDir" -ForegroundColor Green
    exit 0
}

$IsccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

$Iscc = $IsccCandidates | Select-Object -First 1
if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found. Install JRSoftware.InnoSetup and re-run."
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null
Write-Host "==> Compiling Windows Setup EXE with Inno Setup (v$AppVersion)..." -ForegroundColor Cyan
& $Iscc "/DMyAppVersion=$AppVersion" "/O$OutputDir" (Join-Path $Root "packaging\subfetch.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

$InstallerExe = Join-Path $OutputDir "SubFetch-Setup-$AppVersion.exe"
$SizeMB = [math]::Round((Get-Item $InstallerExe).Length / 1MB, 2)
Write-Host "==> Build complete!" -ForegroundColor Green
Write-Host "    Portable Folder : $DistAppDir"
Write-Host "    Windows Setup   : $InstallerExe ($SizeMB MB)"
