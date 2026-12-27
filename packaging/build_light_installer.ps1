<#
.SYNOPSIS
Builds the lightweight online-bootstrapping Windows Setup EXE (SubFetch-Setup-0.1.0-light.exe).
#>
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue)
}
$IconPath = Join-Path $Root "assets\subfetch.ico"
if (-not (Test-Path $IconPath)) {
    if (-not $Python) { throw "Python not found to generate icon." }
    & $Python (Join-Path $Root "packaging\make_icon.py")
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }
}

$Csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $Csc)) {
    throw "C# compiler not found at $Csc"
}

$BuildLight = Join-Path $Root "build_light"
New-Item -ItemType Directory -Force -Path $BuildLight | Out-Null
$LauncherExe = Join-Path $BuildLight "SubFetch.exe"

Write-Host "==> Compiling tiny native SubFetch.exe launcher..." -ForegroundColor Cyan
& $Csc /nologo /optimize+ /target:winexe /win32icon:"$IconPath" /out:"$LauncherExe" /r:System.Windows.Forms.dll (Join-Path $Root "packaging\launcher.cs")
if ($LASTEXITCODE -ne 0) { throw "Launcher compilation failed." }

$IsccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

$Iscc = $IsccCandidates | Select-Object -First 1
if (-not $Iscc) {
    throw "Inno Setup 6 (ISCC.exe) not found."
}

New-Item -ItemType Directory -Force -Path "D:\Subfetch" | Out-Null

Write-Host "==> Compiling lightweight Windows Setup EXE..." -ForegroundColor Cyan
& $Iscc (Join-Path $Root "packaging\subfetch-light.iss")
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

$OutFile = "D:\Subfetch\SubFetch-Setup-0.1.0-light.exe"
$SizeMB = [math]::Round((Get-Item $OutFile).Length / 1MB, 2)
Write-Host "==> Light installer ready: $OutFile ($SizeMB MB)" -ForegroundColor Green
