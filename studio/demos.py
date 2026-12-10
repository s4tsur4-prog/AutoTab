"""Original synthetic practice fixture, never presented as a real song."""
from pathlib import Path


def create_demo(path: Path) -> dict:
    import numpy as np
    import soundfile as sf

    sr = 44100
    duration = 10.0
    signal = np.zeros(int(sr * duration), dtype=np.float64)
    notes = [60, 64, 67, 72, 69, 65, 62, 67]
    expected = []
    for index, pitch in enumerate(notes):
        start = 0.5 + index
        length = 0.72
        time = np.arange(int(sr * length)) / sr
        frequency = 440 * 2 ** ((pitch - 69) / 12)
        # A plucked harmonic tone with a smooth attack and exponential decay.
        envelope = (1 - np.exp(-time * 600)) * np.exp(-time * 4)
        pluck = sum(np.sin(2 * np.pi * frequency * harmonic * time) / harmonic**1.6 for harmonic in range(1, 7))
        offset = int(start * sr)
        signal[offset:offset + len(time)] += pluck * envelope * 0.45
        expected.append({"start": start, "end": start + length, "midi": pitch})
    sf.write(path, np.stack([signal, signal], axis=1), sr, subtype="PCM_16")
    return {"label": "Audio latihan sintetis", "notes": expected, "duration": duration}
