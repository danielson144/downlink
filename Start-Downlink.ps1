$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'Set up the Python environment first. See SETUP.md.' }
& $python -m uvicorn app:app --host 127.0.0.1 --port 8787 --no-access-log --no-proxy-headers
exit $LASTEXITCODE
