$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$python = Join-Path $repoRoot ".build-venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
    py -3 -m venv (Join-Path $repoRoot ".build-venv")
}

& $python -m pip install --upgrade pip
& $python -m pip install -r (Join-Path $PSScriptRoot "requirements-build.txt")
& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name CampusApply `
    --distpath (Join-Path $PSScriptRoot "dist") `
    --workpath (Join-Path $PSScriptRoot "build") `
    --specpath (Join-Path $PSScriptRoot "build") `
    --paths $PSScriptRoot `
    --add-data "$(Join-Path $repoRoot 'SKILL.md');payload/campus-apply" `
    --add-data "$(Join-Path $repoRoot 'SOP.md');payload/campus-apply" `
    --add-data "$(Join-Path $repoRoot 'agents');payload/campus-apply/agents" `
    --add-data "$(Join-Path $repoRoot 'data\resume.example.yaml');payload/campus-apply/data" `
    --add-data "$(Join-Path $repoRoot 'rules');payload/campus-apply/rules" `
    (Join-Path $PSScriptRoot "app.py")

Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $PSScriptRoot "dist\CampusApply.exe")
