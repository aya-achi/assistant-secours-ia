# Démo locale SANS Docker ni Ollama : LLM simulé, Qdrant en mémoire, PWA servie par l'API.
# Lancement :  powershell -ExecutionPolicy Bypass -File .\demo_locale.ps1
# Puis ouvrir http://localhost:8000
param(
    [int]$Port = 8000,
    [ValidateSet('simule', 'ollama')][string]$Mode = 'simule'
)
$ErrorActionPreference = 'Stop'
$racine = $PSScriptRoot

# Environnement Python dans un chemin court (évite la limite de 260 caractères de Windows).
$venv = Join-Path $env:USERPROFILE '.venvs\assistant-secours-ia'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $python)) {
    Write-Host 'Création de l environnement Python 3.11...'
    py -3.11 -m venv $venv
    & $python -m pip install --timeout 120 --retries 10 -r (Join-Path $racine 'api\requirements.txt')
}

$env:LLM_MODE = $Mode
$env:QDRANT_URL = ':memory:'
$env:FICHES_DIR = Join-Path $racine 'data\protocoles'
$env:FRONTEND_DIR = Join-Path $racine 'frontend'
if (-not $env:JWT_SECRET) {
    # Secret aléatoire propre à cette démo (les jetons expirent à l'arrêt du serveur).
    $octets = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($octets)
    $env:JWT_SECRET = -join ($octets | ForEach-Object { $_.ToString('x2') })
}

Write-Host ''
Write-Host "Assistant Secours IA - mode $Mode"
Write-Host "Ouvrir : http://localhost:$Port   (Ctrl+C pour arrêter)"
Write-Host ''
Set-Location (Join-Path $racine 'api')
& $python -m uvicorn main:app --host 127.0.0.1 --port $Port
