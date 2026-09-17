# One-time setup for the construction-monitoring pipeline (Windows PowerShell).
# Native ARM64 Python is expected at: $env:LOCALAPPDATA\Programs\Python\Python312-arm64
# If it is missing, install it first:
#   winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements

$ErrorActionPreference = "Stop"
$ROOT = Split-Path -Parent $PSScriptRoot   # project root (script lives in scripts/)
Set-Location $ROOT

$PY = "$env:LOCALAPPDATA\Programs\Python\Python312-arm64\python.exe"
if (-not (Test-Path $PY)) { $PY = "python" }

# 1) virtual environment
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $PY -m venv .venv
}

$VPY = Join-Path $ROOT ".venv\Scripts\python.exe"

# 2) torch + torchvision first, from the PyTorch CPU index (no win_arm64 wheels on PyPI;
#    SAM2's image processor requires torchvision)
& $VPY -m pip install -U pip setuptools wheel
& $VPY -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.0+cpu torchvision==0.29.0a0+cpu

# 3) everything else from PyPI
& $VPY -m pip install -r requirements.txt

# 4) environment check + model download (~0.9 GB into .\models)
& $VPY tools\check_env.py
& $VPY tools\download_models.py

Write-Host ""
Write-Host "Setup complete. Run the pipeline with:"
Write-Host "  .\.venv\Scripts\python.exe scripts\pipeline.py --images sample_images --out outputs"
