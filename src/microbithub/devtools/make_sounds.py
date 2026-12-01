"""Generate the bundled sound files (siren, chime, beep).

The sounds are synthesised here rather than downloaded, so they are ours to
ship and work offline. Run again after changing a sound:

    python -m microbithub.devtools.make_sounds
"""

from __future__ import annotations

import math
import struct
import wave
from collections.abc import Callable
from pathlib import Path

RATE = 22050
SOUNDS_DIR = Path(__file__).resolve().parent.parent / "assets" / "sounds"


def _render(seconds: float, sample: Callable[[float], float], volume: float = 0.6) -> bytes:
    frames = bytearray()
    for i in range(int(seconds * RATE)):
        v = max(-1.0, min(1.0, sample(i / RATE))) * volume
        frames += struct.pack("<h", int(v * 32767))
    return bytes(frames)


def _fade(t: float, length: float, edge: float = 0.005) -> float:
    """Short fade in/out so the sound does not click."""
    return min(1.0, t / edge, (length - t) / edge)


def beep() -> bytes:
    length = 0.18
    return _render(length, lambda t: math.sin(2 * math.pi * 880 * t) * _fade(t, length))


def chime() -> bytes:
    """Two bell tones (E6 then C6) with a soft decay."""
    length = 1.2

    def bell(t: float, freq: float) -> float:
        if t < 0:
            return 0.0
        env = math.exp(-4.0 * t) * min(1.0, t / 0.004)
        return env * (
            math.sin(2 * math.pi * freq * t) + 0.3 * math.sin(2 * math.pi * 2.76 * freq * t)
        )

    return _render(
        length, lambda t: 0.6 * (bell(t, 1318.5) + bell(t - 0.25, 1046.5)) * _fade(t, length, 0.02)
    )


def siren() -> bytes:
    """One rise-and-fall sweep (600-1200 Hz). Loops without a click: the phase
    and the frequency are back where they started after exactly one second."""
    length = 1.0
    lo, hi = 600.0, 1200.0

    # Frequency f(t) = mid + depth * -cos(2 pi t); phase = 2 pi * integral of f.
    mid, depth = (lo + hi) / 2, (hi - lo) / 2

    def sample(t: float) -> float:
        phase = 2 * math.pi * (mid * t - depth * math.sin(2 * math.pi * t) / (2 * math.pi))
        # A little third harmonic makes it sound less like a test tone.
        return math.sin(phase) + 0.2 * math.sin(3 * phase)

    return _render(length, sample, volume=0.5)


SOUNDS: dict[str, Callable[[], bytes]] = {"beep": beep, "chime": chime, "siren": siren}


def write_all(directory: Path = SOUNDS_DIR) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, make in SOUNDS.items():
        path = directory / f"{name}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(make())
        written.append(path)
    return written


if __name__ == "__main__":
    for p in write_all():
        print(f"wrote {p} ({p.stat().st_size // 1024} kB)")
