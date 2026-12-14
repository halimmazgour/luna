"""Luna's voice, all local: faster-whisper hears you, Piper speaks.

Hold the push-to-talk key (Left Ctrl by default), speak, release. Holding Ctrl as part of a
shortcut (Ctrl+C, Ctrl+V...) is ignored, and so are taps shorter than half a second.
"""

from __future__ import annotations

import os
import re
import threading
import time
import warnings
from typing import Callable

import numpy as np
import sounddevice as sd

import config

warnings.filterwarnings("ignore", category=DeprecationWarning)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
WHISPER_RATE = 16_000
MIN_SECONDS = 0.5
SKIP = ("sound mapper", "primary sound capture")  # Windows' aliases for "the default", not real devices


# ---- microphone -------------------------------------------------------------

def list_mics() -> list[tuple[int, str]]:
    """Connected microphones, once each. Windows lists every device under several drivers,
    sometimes with the name cut short; we keep the first (MME) entry and the longest name."""
    mics: list[tuple[int, str]] = []
    for i, d in enumerate(sd.query_devices()):
        api = sd.query_hostapis(d["hostapi"])["name"]
        name = d["name"].strip()
        if d["max_input_channels"] == 0 or "WDM-KS" in api or any(s in name.lower() for s in SKIP):
            continue
        same = next((k for k, (_, n) in enumerate(mics) if n.startswith(name) or name.startswith(n)), None)
        if same is None:
            mics.append((i, name))
        elif len(name) > len(mics[same][1]):
            mics[same] = (mics[same][0], name)
    return mics


def pick_mic() -> int:
    """config.MIC (part of a name) if set, else the default microphone in Windows sound settings."""
    mics = list_mics()
    if config.MIC:
        for i, name in mics:
            if config.MIC.lower() in name.lower():
                return i
        raise RuntimeError(f"No microphone matching MIC={config.MIC!r}. Type /mics to see what's connected.")
    default = sd.default.device[0]
    if default is not None and default >= 0:
        return default
    if mics:
        return mics[0][0]
    raise RuntimeError("No microphone found. Plug one in or connect your headset, then type /voice to retry.")


class Recorder:
    def __init__(self, device: int):
        self.device = device
        self.rate = int(sd.query_devices(device)["default_samplerate"])
        self.chunks: list[np.ndarray] = []
        self.stream: sd.InputStream | None = None

    def start(self) -> None:
        self.chunks = []
        self.stream = sd.InputStream(device=self.device, samplerate=self.rate, channels=1, dtype="float32",
                                     callback=lambda data, *_: self.chunks.append(data.copy()))
        self.stream.start()

    def stop(self) -> np.ndarray:
        """Stop and return the audio as 16 kHz mono float32, which is what Whisper wants."""
        if self.stream:
            self.stream.stop()
            self.stream.close()
            self.stream = None
        if not self.chunks:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(self.chunks)[:, 0]
        if self.rate != WHISPER_RATE:
            n = int(len(audio) * WHISPER_RATE / self.rate)
            audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
        return audio


# ---- hearing and speaking ---------------------------------------------------

class Ears:
    def __init__(self):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8",
                                  download_root=str(config.MODELS_DIR / "whisper"))

    def transcribe(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(audio, language=config.WHISPER_LANGUAGE or None,
                                            vad_filter=True, beam_size=5, hotwords=config.WHISPER_HINTS or None,
                                            initial_prompt=config.WHISPER_CONTEXT or None)
        return " ".join(s.text.strip() for s in segments).strip()


EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")


def speakable(text: str) -> str:
    """Strip what sounds bad read aloud: markdown, emojis, raw links."""
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_`#>|]", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = EMOJI.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class Mouth:
    def __init__(self):
        from piper_tts import PiperVoice
        self.voice = PiperVoice.load(str(config.MODELS_DIR / "piper" / f"{config.PIPER_VOICE}.onnx"))

    def say(self, text: str) -> None:
        """Speak in the background; returns at once. stop() cuts it off."""
        text = speakable(text)
        if not text:
            return
        chunks = list(self.voice.synthesize(text))
        audio = np.concatenate([c.audio_int16_array for c in chunks])
        sd.play(audio, chunks[0].sample_rate)

    @staticmethod
    def stop() -> None:
        sd.stop()


# ---- push-to-talk -----------------------------------------------------------

class PushToTalk:
    """Calls on_text(transcript) each time you hold the key, speak and let go."""

    def __init__(self, on_text: Callable[[str], None], on_status: Callable[[str], None], mouth: Mouth | None):
        from pynput import keyboard
        self.keyboard = keyboard
        self.key = getattr(keyboard.Key, config.PUSH_TO_TALK_KEY)
        self.on_text, self.on_status, self.mouth = on_text, on_status, mouth
        self.recorder = Recorder(pick_mic())
        self.mic_name = next((n for i, n in list_mics() if i == self.recorder.device),
                             sd.query_devices(self.recorder.device)["name"])
        self.ears: Ears | None = None
        threading.Thread(target=self._load_ears, daemon=True).start()
        self.held_since: float | None = None
        self.combo = False  # another key was pressed while holding: it's a shortcut, not talking
        self.listener = keyboard.Listener(on_press=self._press, on_release=self._release)
        self.listener.start()

    def _load_ears(self) -> None:
        self.ears = Ears()

    def _press(self, key) -> None:
        if key == self.key:
            if self.held_since is None:  # key repeat sends many presses; only the first counts
                self.held_since, self.combo = time.time(), False
                if self.mouth:
                    self.mouth.stop()  # talking over Luna interrupts her
                self.recorder.start()
        elif self.held_since is not None:
            self.combo = True

    def _release(self, key) -> None:
        if key != self.key or self.held_since is None:
            return
        held, self.held_since = time.time() - self.held_since, None
        audio = self.recorder.stop()
        if self.combo or held < MIN_SECONDS:
            return
        threading.Thread(target=self._understand, args=(audio,), daemon=True).start()

    def _understand(self, audio: np.ndarray) -> None:
        while self.ears is None:
            time.sleep(0.1)
        self.on_status("transcribing...")
        text = self.ears.transcribe(audio)
        if text:
            self.on_text(text)
        else:
            self.on_status("didn't catch that")

    def close(self) -> None:
        self.listener.stop()
        self.recorder.stop()
