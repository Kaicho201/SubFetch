<#
.SYNOPSIS
Checks local Python (>=3.11) and FFmpeg/FFprobe, downloads missing dependencies
with retries and multi-source fallbacks, and installs SubFetch into a venv.
Exit codes:
  0 = Success (or Python/packages OK with non-fatal FFmpeg warning)
  2 = Python (>=3.11) unavailable after local scan and all online fallbacks
  3 = Virtual environment / PyPI package installation failed
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir,
    [switch]$Silent,
    [switch]$SkipFfmpeg
)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$AppDir = $AppDir.TrimEnd('\', '"')
$LogFile = Join-Path $AppDir "install.log"
$VenvDir = Join-Path $AppDir ".venv"
$SrcAppDir = Join-Path $AppDir "app"
$BinDir = Join-Path $AppDir "bin"
$ToolsDir = Join-Path $AppDir "tools"
$PythonInstallDir = Join-Path $AppDir "python"
$FfmpegDir = Join-Path $AppDir "ffmpeg"
$FfmpegMissingFlag = Join-Path $AppDir "FFMPEG_MISSING.txt"

function Write-Log {
    param([string]$Message, [string]$Level = "INFO")
    $line = "[{0}] [{1}] {2}" -f (Get-Date -Format "HH:mm:ss"), $Level, $Message
    Write-Host $line
    Add-Content -Path $LogFile -Value $line -Encoding UTF8
}

function Test-PythonCandidate {
    param([string]$ExePath)
    if (-not $ExePath -or -not (Test-Path $ExePath)) { return $false }
    if ($ExePath -like "*\Microsoft\WindowsApps\*") { return $false }
    try {
        $ver = & $ExePath -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $ver) { return $false }
        $parts = $ver.Trim().Split('.')
        $maj = [int]$parts[0]
        $min = [int]$parts[1]
        return ($maj -eq 3 -and $min -ge 11) -or ($maj -gt 3)
    } catch {
        return $false
    }
}

function Find-LocalPython {
    $candidates = New-Object System.Collections.Generic.List[string]

    if (Test-Path $PythonInstallDir) {
        Get-ChildItem -Path $PythonInstallDir -Filter "python.exe" -Recurse -ErrorAction SilentlyContinue |
            ForEach-Object { $candidates.Add($_.FullName) }
    }

    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) { $candidates.Add($cmd.Source) }
    }

    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        foreach ($tag in @("-3.13", "-3.12", "-3.11", "-3")) {
            try {
                $p = & $pyCmd.Source $tag -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $p) { $candidates.Add($p.Trim()) }
            } catch {}
        }
    }

    $roots = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        (Join-Path $env:LOCALAPPDATA "uv\python"),
        (Join-Path $env:ProgramFiles "Python*"),
        "C:\Python3*"
    )
    foreach ($root in $roots) {
        Get-ChildItem -Path $root -Directory -ErrorAction SilentlyContinue |
            Sort-Object Name -Descending |
            ForEach-Object { $candidates.Add((Join-Path $_.FullName "python.exe")) }
    }

    foreach ($cand in ($candidates | Select-Object -Unique)) {
        if (Test-PythonCandidate $cand) {
            return $cand
        }
    }
    return $null
}

function Download-WithRetry {
    param(
        [string]$Url,
        [string]$DestPath,
        [int]$MaxAttempts = 3
    )
    $ProgressPreference = 'SilentlyContinue'
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        try {
            Write-Log "Downloading ($attempt/$MaxAttempts): $Url"
            Invoke-WebRequest -Uri $Url -OutFile $DestPath -UseBasicParsing -MaximumRedirection 10 -TimeoutSec 60
            if ((Test-Path $DestPath) -and ((Get-Item $DestPath).Length -gt 0)) {
                return $true
            }
        } catch {
            Write-Log "Attempt $attempt failed for $Url : $($_.Exception.Message)" "WARN"
            if ($attempt -lt $MaxAttempts) {
                Start-Sleep -Seconds ([math]::Pow(2, $attempt - 1))
            }
        }
    }
    return $false
}

function Ensure-Uv {
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($uvCmd -and $uvCmd.Source) { return $uvCmd.Source }
    $localUv = Join-Path $ToolsDir "uv\uv.exe"
    if (Test-Path $localUv) { return $localUv }

    New-Item -ItemType Directory -Force -Path (Join-Path $ToolsDir "uv") | Out-Null
    $zipPath = Join-Path $env:TEMP "subfetch_uv.zip"
    $ok = Download-WithRetry "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" $zipPath
    if (-not $ok) { return $null }

    try {
        Expand-Archive -Path $zipPath -DestinationPath (Join-Path $ToolsDir "uv") -Force
        $found = Get-ChildItem -Path (Join-Path $ToolsDir "uv") -Filter "uv.exe" -Recurse | Select-Object -First 1
        if ($found) { return $found.FullName }
    } catch {
        Write-Log "Failed to extract uv archive: $($_.Exception.Message)" "WARN"
    } finally {
        Remove-Item -Force $zipPath -ErrorAction SilentlyContinue
    }
    return $null
}

function Ensure-Python {
    $found = Find-LocalPython
    if ($found) {
        Write-Log "Found local Python: $found"
        return @{ Python = $found; Uv = (Get-Command uv -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue) }
    }

    Write-Log "No local Python >= 3.11 found. Attempting automatic installation..." "WARN"

    # Strategy 1: Portable Python 3.13 via uv (no MSI/admin lock)
    $uvExe = Ensure-Uv
    if ($uvExe) {
        try {
            Write-Log "Installing standalone Python 3.13 via uv..."
            New-Item -ItemType Directory -Force -Path $PythonInstallDir | Out-Null
            & $uvExe python install 3.13 --install-dir $PythonInstallDir
            if ($LASTEXITCODE -eq 0) {
                $py = Find-LocalPython
                if ($py) {
                    Write-Log "Installed portable Python via uv: $py"
                    return @{ Python = $py; Uv = $uvExe }
                }
            }
        } catch {
            Write-Log "uv Python install failed: $($_.Exception.Message)" "WARN"
        }
    }

    # Strategy 2: Windows Package Manager (winget)
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        try {
            Write-Log "Trying fallback via winget (Python.Python.3.13)..."
            & $winget.Source install --id Python.Python.3.13 -e --silent --accept-package-agreements --accept-source-agreements
            $py = Find-LocalPython
            if ($py) {
                Write-Log "Installed Python via winget: $py"
                return @{ Python = $py; Uv = $uvExe }
            }
        } catch {
            Write-Log "winget Python install failed: $($_.Exception.Message)" "WARN"
        }
    }

    # Strategy 3: Direct python.org installer
    $pySetup = Join-Path $env:TEMP "python-3.13.12-amd64.exe"
    if (Download-WithRetry "https://www.python.org/ftp/python/3.13.12/python-3.13.12-amd64.exe" $pySetup) {
        try {
            Write-Log "Running python.org silent per-user installer..."
            $proc = Start-Process -FilePath $pySetup -ArgumentList "/quiet","InstallAllUsers=0","PrependPath=1","Include_test=0","Include_doc=0" -Wait -PassThru
            if ($proc.ExitCode -eq 0) {
                $py = Find-LocalPython
                if ($py) {
                    Write-Log "Installed Python via python.org: $py"
                    return @{ Python = $py; Uv = $uvExe }
                }
            }
        } catch {
            Write-Log "python.org installer failed: $($_.Exception.Message)" "WARN"
        } finally {
            Remove-Item -Force $pySetup -ErrorAction SilentlyContinue
        }
    }

    return $null
}

function Install-PackagesWithPip {
    param([string]$PythonExe)
    try {
        if (Test-Path $VenvDir) { Remove-Item -Recurse -Force $VenvDir }
        & $PythonExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { return $false }
        $venvPy = Join-Path $VenvDir "Scripts\python.exe"
        if (-not (Test-Path $venvPy)) { return $false }

        & $venvPy -m pip install --no-cache-dir --retries 3 --timeout 30 --upgrade pip setuptools wheel
        if ($LASTEXITCODE -ne 0) { return $false }
        & $venvPy -m pip install --no-cache-dir --retries 3 --timeout 45 --no-build-isolation $SrcAppDir
        return ($LASTEXITCODE -eq 0)
    } catch {
        Write-Log "pip setup failed: $($_.Exception.Message)" "WARN"
        return $false
    }
}

function Install-PackagesWithUv {
    param([string]$UvExe, [string]$PythonExe)
    try {
        & $UvExe venv $VenvDir --python $PythonExe --seed --clear
        if ($LASTEXITCODE -ne 0) { return $false }
        $venvPy = Join-Path $VenvDir "Scripts\python.exe"
        if (-not (Test-Path $venvPy)) { return $false }
        & $UvExe pip install --no-cache --python $venvPy setuptools wheel $SrcAppDir
        return ($LASTEXITCODE -eq 0)
    } catch {
        Write-Log "uv pip setup failed: $($_.Exception.Message)" "WARN"
        return $false
    }
}

function Find-LocalFfmpeg {
    $ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
    $fp = Get-Command ffprobe -ErrorAction SilentlyContinue
    if ($ff -and $fp -and (Test-Path $ff.Source) -and (Test-Path $fp.Source)) {
        return @($ff.Source, $fp.Source)
    }

    $localFf = Join-Path $FfmpegDir "ffmpeg.exe"
    $localFp = Join-Path $FfmpegDir "ffprobe.exe"
    if ((Test-Path $localFf) -and (Test-Path $localFp)) {
        return @($localFf, $localFp)
    }

    $wingetLinks = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links"
    if ((Test-Path (Join-Path $wingetLinks "ffmpeg.exe")) -and (Test-Path (Join-Path $wingetLinks "ffprobe.exe"))) {
        return @((Join-Path $wingetLinks "ffmpeg.exe"), (Join-Path $wingetLinks "ffprobe.exe"))
    }

    $wingetPkgRoot = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $wingetPkgRoot) {
        $pkgFf = Get-ChildItem -Path $wingetPkgRoot -Filter "ffmpeg.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        $pkgFp = Get-ChildItem -Path $wingetPkgRoot -Filter "ffprobe.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($pkgFf -and $pkgFp) {
            return @($pkgFf.FullName, $pkgFp.FullName)
        }
    }
    return $null
}

function Ensure-Ffmpeg {
    if ($SkipFfmpeg) {
        Write-Log "Skipping FFmpeg setup (-SkipFfmpeg requested)." "WARN"
        return $true
    }

    $pair = Find-LocalFfmpeg
    if ($pair) {
        Write-Log "FFmpeg & FFprobe already available locally ($($pair[0])) - skipping download."
        if (Test-Path $FfmpegMissingFlag) { Remove-Item -Force $FfmpegMissingFlag -ErrorAction SilentlyContinue }
        return $true
    }

    Write-Log "FFmpeg/FFprobe not found locally. Attempting download for embedded subtitle extraction..."
    $ffMirrors = @(
        "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
        "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
    )
    $ffZip = Join-Path $env:TEMP "subfetch_ffmpeg.zip"
    $ffTempExtract = Join-Path $env:TEMP "subfetch_ffmpeg_extract"

    foreach ($url in $ffMirrors) {
        if (Download-WithRetry $url $ffZip 2) {
            try {
                if (Test-Path $ffTempExtract) { Remove-Item -Recurse -Force $ffTempExtract }
                Write-Log "Extracting ffmpeg.exe and ffprobe.exe..."
                Expand-Archive -Path $ffZip -DestinationPath $ffTempExtract -Force
                $binFf = Get-ChildItem -Path $ffTempExtract -Filter "ffmpeg.exe" -Recurse | Select-Object -First 1
                $binFp = Get-ChildItem -Path $ffTempExtract -Filter "ffprobe.exe" -Recurse | Select-Object -First 1
                if ($binFf -and $binFp) {
                    New-Item -ItemType Directory -Force -Path $FfmpegDir | Out-Null
                    Copy-Item -Force $binFf.FullName (Join-Path $FfmpegDir "ffmpeg.exe")
                    Copy-Item -Force $binFp.FullName (Join-Path $FfmpegDir "ffprobe.exe")
                    Remove-Item -Force $ffZip -ErrorAction SilentlyContinue
                    Remove-Item -Recurse -Force $ffTempExtract -ErrorAction SilentlyContinue
                    if (Test-Path $FfmpegMissingFlag) { Remove-Item -Force $FfmpegMissingFlag -ErrorAction SilentlyContinue }
                    Write-Log "Installed FFmpeg & FFprobe into $FfmpegDir"
                    return $true
                }
            } catch {
                Write-Log "Failed extracting FFmpeg from $url : $($_.Exception.Message)" "WARN"
            }
        }
    }
    Remove-Item -Force $ffZip -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $ffTempExtract -ErrorAction SilentlyContinue

    # Final FFmpeg fallback: winget
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        try {
            Write-Log "Trying FFmpeg fallback via winget (Gyan.FFmpeg.Essentials)..."
            & $winget.Source install --id Gyan.FFmpeg.Essentials -e --silent --accept-package-agreements --accept-source-agreements
            if (Find-LocalFfmpeg) {
                if (Test-Path $FfmpegMissingFlag) { Remove-Item -Force $FfmpegMissingFlag -ErrorAction SilentlyContinue }
                Write-Log "Installed FFmpeg via winget."
                return $true
            }
        } catch {
            Write-Log "winget FFmpeg install failed: $($_.Exception.Message)" "WARN"
        }
    }

    # Non-fatal degradation: online subtitle features work without FFmpeg
    Write-Log "Could not download FFmpeg automatically. Online subtitle downloads will still work; embedded track extraction requires FFmpeg." "WARN"
    @(
        "FFmpeg & FFprobe could not be installed automatically.",
        "Online subtitle search and download still work normally.",
        "To enable embedded subtitle extraction, install FFmpeg using:",
        "  winget install --id Gyan.FFmpeg.Essentials -e",
        "or download from https://www.gyan.dev/ffmpeg/builds/ and place ffmpeg.exe + ffprobe.exe in:",
        "  $FfmpegDir",
        "Then re-run Repair-Dependencies.bat."
    ) | Set-Content -Path $FfmpegMissingFlag -Encoding UTF8
    return $false
}

function Show-RecoveryBanner {
    param([string]$Headline, [int]$ExitCode)
    Write-Host ""
    Write-Host "================================================================" -ForegroundColor Red
    Write-Host "  SubFetch Dependency Setup Incomplete: $Headline" -ForegroundColor Red
    Write-Host "================================================================" -ForegroundColor Red
    Write-Host "How to resolve this:" -ForegroundColor Yellow
    Write-Host "  1. Check your internet connection / VPN / proxy, then run:"
    Write-Host "       $AppDir\Repair-Dependencies.bat"
    Write-Host "  2. Or install Python 3.11+ manually:"
    Write-Host "       winget install --id Python.Python.3.13 -e"
    Write-Host "       or https://www.python.org/downloads/windows/"
    Write-Host "  3. Or use the zero-internet offline installer: SubFetch-Setup-0.1.0.exe"
    Write-Host ""
    Write-Host "Detailed steps : $AppDir\DEPENDENCIES_GUIDE.txt"
    Write-Host "Install log    : $LogFile"
    Write-Host "================================================================" -ForegroundColor Red
    exit $ExitCode
}

if (Test-Path $LogFile) { Remove-Item -Force $LogFile }
Write-Log "=== SubFetch Light Installer Bootstrapper ==="
Write-Log "Install directory: $AppDir"

$pyResult = Ensure-Python
if (-not $pyResult) {
    Write-Log "Unable to find or install Python 3.11+ automatically." "ERROR"
    Show-RecoveryBanner "Python 3.11+ could not be installed." 2
}

$localPython = $pyResult.Python
$uvExe = $pyResult.Uv

Write-Log "Installing SubFetch and Python dependencies into $VenvDir ..."
$pkgOk = $false
if ($uvExe) {
    $pkgOk = Install-PackagesWithUv -UvExe $uvExe -PythonExe $localPython
    if (-not $pkgOk) {
        Write-Log "uv install failed; falling back to python -m venv + pip..." "WARN"
        $pkgOk = Install-PackagesWithPip -PythonExe $localPython
    }
} else {
    $pkgOk = Install-PackagesWithPip -PythonExe $localPython
    if (-not $pkgOk) {
        Write-Log "pip install failed; attempting fallback via uv..." "WARN"
        $uvExe = Ensure-Uv
        if ($uvExe) {
            $pkgOk = Install-PackagesWithUv -UvExe $uvExe -PythonExe $localPython
        }
    }
}

if (-not $pkgOk) {
    Write-Log "Python package installation failed (check internet/PyPI connectivity)." "ERROR"
    Show-RecoveryBanner "Failed to download SubFetch Python packages from PyPI." 3
}

# Create CLI wrapper in bin\subfetch.cmd
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$subfetchExe = Join-Path $VenvDir "Scripts\subfetch.exe"
"@echo off`r`n`"$subfetchExe`" %*`r`nexit /b %ERRORLEVEL%`r`n" | Set-Content -Path (Join-Path $BinDir "subfetch.cmd") -Encoding ASCII
Write-Log "Created CLI wrapper at $(Join-Path $BinDir 'subfetch.cmd')"

# FFmpeg check + non-fatal fallback
$null = Ensure-Ffmpeg

# Remove temporary bootstrapper tools so no unneeded cache/binaries remain on disk
if (Test-Path $ToolsDir) {
    Remove-Item -Recurse -Force $ToolsDir -ErrorAction SilentlyContinue
}

Write-Log "SubFetch light installation completed successfully."
exit 0
