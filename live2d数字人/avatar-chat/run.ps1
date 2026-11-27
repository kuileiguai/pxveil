# Starts the avatar chat server on http://127.0.0.1:8000
param(
  [int]$Port = 8000,
  [string]$Bind = "127.0.0.1",
  [switch]$Reload
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Join-Path $here ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $python)) {
  throw "缺少虚拟环境：$python`n先运行  python -m venv .venv  然后  .\.venv\Scripts\python.exe -m pip install fastapi uvicorn[standard] pywin32"
}

$env:PYTHONIOENCODING = "utf-8"
Set-Location -LiteralPath $here

$args = @("-m", "uvicorn", "server.app:app", "--host", $Bind, "--port", "$Port")
if ($Reload) { $args += "--reload" }

Write-Host "数字人对话: http://${Bind}:$Port" -ForegroundColor Cyan
& $python @args
