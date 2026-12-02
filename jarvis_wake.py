"""Hands-free Jarvis: say "Hey Jarvis", then speak your request.

Flow: listen for the wake word -> beep -> record until you stop talking ->
transcribe -> ask the model -> speak the reply -> accept a few follow-ups
without repeating the wake word -> go back to waiting.

Start it with start-jarvis.bat (option 3), or from the OpenJarvis folder:

    uv run --extra desktop --extra voice --with openwakeword==0.4.0 python ..\\jarvis_wake.py

Wake word detection runs on your computer. The bundled "hey_jarvis" model is
licensed CC BY-NC-SA 4.0 (personal, non-commercial use).
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
import warnings
import wave

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
warnings.filterwarnings("ignore")

SAMPLE_RATE = 16000
FRAME = 1280  # 80 ms of audio, the chunk size openWakeWord expects
MAX_HISTORY_TURNS = 4

PERSONA = (
    "You are Jarvis, a calm, polite and quick-witted voice assistant. "
    "Your reply will be spoken aloud, so answer in one to three short "
    "sentences of plain text. No lists, no markdown, no emojis."
)

EXIT_PHRASES = (
    "goodbye jarvis",
    "good bye jarvis",
    "shut down jarvis",
    "shutdown jarvis",
    "quit jarvis",
    "exit jarvis",
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description='Hands-free Jarvis with a "Hey Jarvis" wake word.'
    )
    p.add_argument(
        "--threshold",
        type=float,
        default=0.5,
        help="Wake word sensitivity from 0 to 1. Lower reacts more easily "
        "(default 0.5).",
    )
    p.add_argument(
        "--silence-level",
        type=int,
        default=200,
        help="Loudness below this counts as silence while recording "
        "(default 200). Raise it in a noisy room, lower it for a quiet mic.",
    )
    p.add_argument(
        "--follow-ups",
        type=int,
        default=3,
        help="Follow-up questions accepted without repeating the wake word "
        "(default 3, use 0 to turn off).",
    )
    p.add_argument("--mic", type=int, default=None, help="Microphone number.")
    p.add_argument(
        "--list-mics", action="store_true", help="List microphones and exit."
    )
    p.add_argument(
        "--show-scores",
        action="store_true",
        help="Print wake word scores so you can tune --threshold.",
    )
    p.add_argument("--no-beep", action="store_true", help="No sound after wake.")
    p.add_argument(
        "--max-tokens",
        type=int,
        default=None,
        help="Reply length limit. Leave unset to use your OpenJarvis config.",
    )
    p.add_argument("--engine", default=None, help="Engine, e.g. ollama.")
    p.add_argument("--model", default=None, help="Model name override.")
    return p.parse_args()


def list_mics() -> None:
    import sounddevice as sd

    default_in = sd.default.device[0]
    for index, dev in enumerate(sd.query_devices()):
        if dev["max_input_channels"] > 0:
            mark = "  (default)" if index == default_in else ""
            print(f"{index}: {dev['name']}{mark}")


def load_wake_model():
    try:
        import openwakeword
        from openwakeword.model import Model
    except ImportError:
        sys.exit(
            "openWakeWord is not installed. Start this through "
            "start-jarvis.bat so it is added automatically."
        )
    paths = [
        p
        for p in openwakeword.get_pretrained_model_paths()
        if "hey_jarvis" in os.path.basename(p)
    ]
    if not paths:
        sys.exit(
            "The hey_jarvis wake word model was not found. "
            "Use openwakeword==0.4.0, which bundles it."
        )
    return Model(wakeword_model_paths=paths)


def beep() -> None:
    try:
        import numpy as np
        import sounddevice as sd

        rate = 24000
        t = np.linspace(0, 0.12, int(rate * 0.12), endpoint=False)
        tone = (0.25 * np.sin(2 * np.pi * 880 * t)).astype("float32")
        sd.play(tone, rate)
        sd.wait()
    except Exception:
        pass  # A missing beep must never stop the assistant.


def flush_wake_model(model) -> None:
    """Forget the audio heard so far.

    Model.reset() only clears the score history. The audio features inside the
    model still hold the last second or so, including a previous "Hey Jarvis",
    which made it wake again the moment listening resumed. Feeding silence
    pushes that old audio out.
    """
    import numpy as np

    silence = np.zeros(FRAME, dtype=np.int16)
    for _ in range(40):  # about 3 seconds
        model.predict(silence)
    model.reset()


def wait_for_wake_word(model, threshold: float, show_scores: bool, console) -> None:
    import sounddevice as sd

    flush_wake_model(model)
    last_print = 0.0
    with sd.InputStream(
        samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME
    ) as stream:
        while True:
            data, _overflowed = stream.read(FRAME)
            scores = model.predict(data[:, 0])
            score = max(scores.values()) if scores else 0.0
            if show_scores and score >= 0.15 and time.time() - last_print > 0.3:
                console.print(f"[dim]wake score {score:.2f}[/dim]")
                last_print = time.time()
            if score >= threshold:
                return


def loudest_level(wav_bytes: bytes) -> tuple[float, float]:
    """Return (seconds recorded, loudest 1024-sample chunk RMS)."""
    import numpy as np

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        raw = wf.readframes(wf.getnframes())
        rate = wf.getframerate() or SAMPLE_RATE
    samples = np.frombuffer(raw, dtype=np.int16).astype("float64")
    peak = 0.0
    for start in range(0, len(samples), 1024):
        chunk = samples[start : start + 1024]
        if len(chunk):
            peak = max(peak, float((chunk**2).mean() ** 0.5))
    return len(samples) / rate, peak


def has_speech(wav_bytes: bytes, level: int) -> bool:
    """True if any 1024-sample chunk is louder than the silence level."""
    return loudest_level(wav_bytes)[1] > level


def listen(session, console, silence_level: int) -> str | None:
    from openjarvis.speech.voice_io import record_until_silence

    backend = session.get_stt_backend()
    if backend is None:
        console.print(
            "[red]No speech-to-text backend is available. Install the voice "
            "packages with: uv sync --extra desktop --extra voice[/red]"
        )
        raise SystemExit(1)

    console.print("[cyan]Listening...[/cyan]")
    try:
        # Wait up to 8 seconds for you to start talking after the beep.
        audio = record_until_silence(
            silence_threshold=silence_level, startup_silence_seconds=8.0
        )
        seconds, peak = loudest_level(audio)
        if peak <= silence_level:
            console.print(
                f"[dim yellow]Heard only quiet ({seconds:.1f}s, loudest {peak:.0f}, "
                f"needs more than {silence_level}). Speak louder, or lower "
                "--silence-level.[/dim yellow]"
            )
            return None  # Avoid Whisper inventing words from silence.
        console.print(f"[dim]Transcribing {seconds:.1f}s (loudest {peak:.0f})...[/dim]")
        result = backend.transcribe(
            audio, format="wav", language=session.get_stt_language()
        )
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        console.print(f"[red]Microphone or transcription error: {exc!s}[/red]")
        return None
    text = result.text.strip()
    if not text:
        console.print(
            "[dim yellow]Could not make out any words. Say your request right "
            "after the beep.[/dim yellow]"
        )
    return text or None


def clean_for_speech(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"^\s*[-*]\s+", "", text, flags=re.M)
    text = re.sub(r"[*_#`>~]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or "Sorry, I have nothing to say to that."


def build_prompt(history: list[tuple[str, str]], text: str) -> str:
    lines = [PERSONA, ""]
    for user, reply in history[-MAX_HISTORY_TURNS:]:
        lines += [f"User: {user}", f"Jarvis: {reply}"]
    lines += [f"User: {text}", "Jarvis:"]
    return "\n".join(lines)


def ask_model(jarvis, history, text: str, max_tokens: int | None) -> str:
    reply = jarvis.ask(build_prompt(history, text), max_tokens=max_tokens)
    return clean_for_speech(reply)


def is_exit(text: str) -> bool:
    normalized = re.sub(r"[^a-z ]", "", text.lower()).strip()
    return any(phrase in normalized for phrase in EXIT_PHRASES)


def run_conversation(args, session, jarvis, history, console, speak) -> bool:
    """One wake-up: answer, then allow follow-ups. Returns False to quit."""
    from rich.markup import escape

    follow_ups_left = args.follow_ups
    while True:
        text = listen(session, console, args.silence_level)
        if not text:
            return True  # Nothing heard: go back to waiting for the wake word.
        console.print(f"[bold]You:[/bold] {escape(text)}")
        if is_exit(text):
            speak("Goodbye.", console, session)
            return False
        console.print("[dim]Thinking...[/dim]")
        try:
            reply = ask_model(jarvis, history, text, args.max_tokens)
        except Exception as exc:
            console.print(f"[red]Model error: {escape(str(exc))}[/red]")
            return True
        console.print(f"[bold cyan]Jarvis:[/bold cyan] {escape(reply)}")
        history.append((text, reply))
        del history[:-MAX_HISTORY_TURNS]
        speak(reply, console, session)
        if follow_ups_left <= 0:
            return True
        follow_ups_left -= 1
        console.print("[dim]Listening for a follow-up...[/dim]")


def main() -> None:
    args = parse_args()
    if args.list_mics:
        list_mics()
        return

    from rich.console import Console

    console = Console()
    if args.mic is not None:
        import sounddevice as sd

        sd.default.device[0] = args.mic

    from openjarvis import Jarvis
    from openjarvis.cli._voice_chat import VoiceSession, speak

    console.print("Warming up. The first start can take a minute...")
    wake_model = load_wake_model()
    session = VoiceSession()
    session.warm_up()
    jarvis = Jarvis(engine_key=args.engine, model=args.model)
    history: list[tuple[str, str]] = []

    console.print(
        '[green]Ready.[/green] Say "Hey Jarvis". Press Ctrl+C to quit, '
        'or say "goodbye Jarvis".'
    )
    try:
        while True:
            console.print("[dim]Waiting for the wake word...[/dim]")
            wait_for_wake_word(wake_model, args.threshold, args.show_scores, console)
            if not args.no_beep:
                beep()
            if not run_conversation(args, session, jarvis, history, console, speak):
                break
    except KeyboardInterrupt:
        console.print("\nGoodbye.")
    finally:
        jarvis.close()


if __name__ == "__main__":
    main()
