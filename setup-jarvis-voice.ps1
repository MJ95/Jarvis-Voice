# One-shot setup for OpenJarvis voice mode on native Windows 10 (1809+) or 11.
# Run in PowerShell on the computer that has your microphone and speakers:
#   powershell -ExecutionPolicy Bypass -File .\setup-jarvis-voice.ps1
$ErrorActionPreference = "Stop"

function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

function Ensure-Tool($cmd, $wingetId, $name) {
    if (Have $cmd) { return }
    if (-not (Have "winget")) {
        Write-Host "Missing $name and winget is not available. Install $name manually, then re-run."
        exit 1
    }
    Write-Host "==> Installing $name with winget"
    winget install --id $wingetId -e --accept-package-agreements --accept-source-agreements
    if (-not (Have $cmd)) {
        Write-Host ""
        Write-Host "$name was installed but is not on PATH in this window yet."
        Write-Host "Close PowerShell, open a new one, and run this script again."
        exit 0
    }
}

Write-Host "==> Checking prerequisites"
Ensure-Tool "git"    "Git.Git"          "Git"
Ensure-Tool "uv"     "astral-sh.uv"     "uv"
Ensure-Tool "ollama" "Ollama.Ollama"    "Ollama"

# espeak-ng is used by the local Kokoro voice for unusual words.
Write-Host "==> Checking espeak-ng (optional, used by the Kokoro voice)"
if (-not (Have "espeak-ng")) {
    try {
        winget install --id eSpeak-NG.eSpeak-NG -e --accept-package-agreements --accept-source-agreements
    } catch {
        Write-Host "Could not install espeak-ng automatically. Voice may still work; continuing."
    }
}

Write-Host "==> Getting OpenJarvis"
if (-not (Test-Path "OpenJarvis")) {
    git clone https://github.com/open-jarvis/OpenJarvis.git
}
Set-Location OpenJarvis

Write-Host "==> Installing OpenJarvis with speech input and voice output"
uv sync --extra desktop --extra voice
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing OpenJarvis failed. See the error above."
    exit 1
}

Write-Host "==> Making sure Ollama is running and has a model"
try { ollama list | Out-Null } catch {
    Start-Process -WindowStyle Hidden ollama -ArgumentList "serve"
    Start-Sleep -Seconds 5
}
ollama pull qwen3.5:4b

Write-Host "==> Health check"
try { uv run jarvis doctor } catch { Write-Host "doctor reported problems; continuing." }

Write-Host ""
Write-Host "Setup done. Starting voice chat."
Write-Host "Type a message, or press Enter to record speech. Ctrl+C interrupts playback."
uv run jarvis chat --voice
