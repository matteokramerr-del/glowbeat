# Builds "Glowbeat Setup <version>.exe" in packaging\dist.
#
# Glowbeat.exe (the C launcher) and runtime\ (the trimmed Python with PySide6, numpy, comtypes,
# winrt and pyaudiowpatch) come from an installed Glowbeat, by default the one on this PC. The app
# code comes from this source folder. Needs NSIS (winget install NSIS.NSIS).
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
param(
    [string]$Base = "$env:LOCALAPPDATA\Programs\Glowbeat",
    [string]$Stage = "$env:TEMP\glowbeat_build"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$version = (Select-String -Path "$root\glowbeat\__init__.py" -Pattern 'APP_VERSION = "([^"]+)"').Matches[0].Groups[1].Value
$makensis = @("${env:ProgramFiles(x86)}\NSIS\makensis.exe", "$env:ProgramFiles\NSIS\makensis.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $makensis) { throw "NSIS is missing. Install it with: winget install NSIS.NSIS" }
foreach ($need in "Glowbeat.exe", "runtime\python.exe", "runtime\python312.dll") {
    if (-not (Test-Path "$Base\$need")) { throw "No installed Glowbeat to take $need from at $Base" }
}

# 1. stage: the launcher and its DLLs, the runtime, then this source as app\
$out = "$Stage\Glowbeat"
if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force "$out\app" | Out-Null
Get-ChildItem $Base -File | Where-Object { $_.Name -ne "Uninstall Glowbeat.exe" } | Copy-Item -Destination $out
Copy-Item "$Base\runtime" "$out\runtime" -Recurse
Copy-Item "$root\glowbeat" "$out\app\glowbeat" -Recurse
foreach ($f in "run_glowbeat.pyw", "requirements.txt", "glowbeat.ico", "pycheck.py") { Copy-Item "$root\$f" "$out\app" }
# nothing left over from running: compiled caches, the COM wrapper cache, update leftovers
Get-ChildItem $out -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
$gen = "$out\runtime\Lib\site-packages\comtypes\gen"
if (Test-Path $gen) { Get-ChildItem $gen -Exclude "__init__.py" | Remove-Item -Recurse -Force }
Get-ChildItem "$out\app" -Recurse -Include "*.zip", "*.failed", "*.tmp" | Remove-Item -Force

# 2. check the staged copy starts: every library loads and both views draw
$report = "$Stage\selftest.txt"
$p = Start-Process -FilePath "$out\Glowbeat.exe" -ArgumentList "--selftest", "`"$report`"" -Wait -PassThru
Get-Content $report
if ($p.ExitCode -ne 0) { throw "The staged Glowbeat failed its self test (code $($p.ExitCode))" }

# 3. the installer
$dist = "$PSScriptRoot\dist"
New-Item -ItemType Directory -Force $dist | Out-Null
Copy-Item "$root\glowbeat.ico" "$PSScriptRoot\installer\glowbeat.ico" -Force
& $makensis /V2 "/DVERSION=$version" "/DBUILD_DIR=$out" "/DOUT_DIR=$dist" "$PSScriptRoot\installer\glowbeat.nsi"
if ($LASTEXITCODE -ne 0) { throw "makensis failed ($LASTEXITCODE)" }
Remove-Item "$PSScriptRoot\installer\glowbeat.ico" -Force
$exe = Get-Item "$dist\Glowbeat Setup $version.exe"
"built $($exe.FullName) ($([math]::Round($exe.Length / 1MB, 1)) MB)"
