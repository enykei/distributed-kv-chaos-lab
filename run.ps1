param([Parameter(Position=0)][string]$Target = "all", [switch]$Native)
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    $Python = if (Test-Path .venv\Scripts\python.exe) { ".venv\Scripts\python.exe" } else { "python" }
    if ($Native) { & $Python lab.py $Target --native }
    else { & $Python lab.py $Target }
    if ($LASTEXITCODE -ne 0) { throw "Lab command failed ($LASTEXITCODE)" }
} finally {
    Pop-Location
}
