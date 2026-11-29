$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { $python = Get-Command py -ErrorAction SilentlyContinue }
if (-not $python) { throw 'Python 3.9 or newer is required to serve the dashboard.' }

$url = 'http://127.0.0.1:8765'
$listener = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if (-not $listener) {
    Start-Process -FilePath $python.Source -ArgumentList @((Join-Path $root 'server.py')) -WindowStyle Hidden
    Start-Sleep -Seconds 2
}
Start-Process $url

