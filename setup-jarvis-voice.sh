#!/usr/bin/env bash
# One-shot setup for OpenJarvis voice mode on macOS or Linux.
# Run this on the computer that has your microphone and speakers.
set -euo pipefail

need() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "Missing: $1 -> $2"
    exit 1
  }
}

echo "==> Checking prerequisites"
need git "install from https://git-scm.com/downloads"
need uv "install from https://docs.astral.sh/uv/getting-started/installation/"
need ollama "install from https://ollama.com/download"

echo "==> Installing espeak-ng (needed by the Kokoro voice)"
if ! command -v espeak-ng >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    brew install espeak-ng
  elif command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update && sudo apt-get install -y espeak-ng libportaudio2
  else
    echo "Please install espeak-ng with your package manager, then re-run."
    exit 1
  fi
fi

echo "==> Getting OpenJarvis"
[ -d OpenJarvis ] || git clone https://github.com/open-jarvis/OpenJarvis.git
cd OpenJarvis

echo "==> Installing OpenJarvis with speech input and voice output"
uv sync --extra desktop --extra voice

echo "==> Making sure Ollama is running and has a model"
if ! ollama list >/dev/null 2>&1; then
  (ollama serve >/dev/null 2>&1 &)
  sleep 5
fi
ollama pull qwen3.5:4b

echo "==> Health check"
uv run jarvis doctor || true

echo
echo "Setup done. Starting voice chat."
echo "Type a message, or press Enter to record speech. Ctrl+C interrupts playback."
uv run jarvis chat --voice
