#!/usr/bin/env python3
"""Run a bounded real-engine smoke check, or analyze a supplied audio clip.

Synthetic results validate integration only and must not be presented as
accuracy on commercial songs, playing techniques, or original fingering.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_engine import analyze_audio


def synthetic_phrase(path: Path):
    sr = 22050
    samples = np.zeros(int(sr * 7.0), dtype=np.float64)
    truth = []
    for i, pitch in enumerate([60, 62, 64, 65, 67, 69, 71, 72]):
        start, length = 0.3 + i * 0.75, 0.55
        time = np.arange(int(length * sr)) / sr
        frequency = 440 * 2 ** ((pitch - 69) / 12)
        envelope = np.minimum(time / 0.008, 1) * np.exp(-time * 4.0)
        envelope *= np.minimum((length - time) / 0.035, 1)
        note = sum((0.5 / harmonic) * np.sin(2 * np.pi * frequency * harmonic * time)
                   for harmonic in range(1, 5)) * envelope
        offset = round(start * sr)
        samples[offset:offset + len(note)] += note
        truth.append({"midi": pitch, "start": start, "end": start + length})
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return truth


def comparison(truth, detected):
    # Maximum one-to-one pitch+onset matching; no matching a single prediction
    # repeatedly to several reference notes.
    from scipy.optimize import linear_sum_assignment
    if not truth or not detected:
        matched = 0
    else:
        cost = np.full((len(truth), len(detected)), 1000.0)
        for i, reference in enumerate(truth):
            for j, candidate in enumerate(detected):
                distance = abs(reference["start"] - candidate["start"])
                if reference["midi"] == candidate["midi"] and distance <= 0.1:
                    cost[i, j] = distance
        rows, columns = linear_sum_assignment(cost)
        matched = int(np.count_nonzero(cost[rows, columns] < 1))
    precision = matched / len(detected) if detected else 0.0
    recall = matched / len(truth) if truth else 0.0
    return {"reference_notes": len(truth), "detected_notes": len(detected),
            "pitch_onset_matches_100ms": matched,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0,
            "scope": "Synthetic plumbing check only; no real-song accuracy claim."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--separate", action="store_true")
    parser.add_argument("--work-dir", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="studio-audio-check-") as temporary:
        work_dir = args.work_dir or Path(temporary)
        work_dir.mkdir(parents=True, exist_ok=True)
        path = args.audio or work_dir / "synthetic-phrase.wav"
        truth = synthetic_phrase(path) if args.audio is None else None
        result = analyze_audio(path, work_dir, {"separate": args.separate},
                               lambda percent, message: print(f"{percent}% {message}", file=sys.stderr, flush=True))
        report = {"engines": result["engines"], "duration": result["duration"],
                  "bpm": result["bpm"], "key": result["key"], "note_count": len(result["notes"]),
                  "chords": result["chords"], "warnings": result["warnings"]}
        if truth is not None:
            report["synthetic_check"] = comparison(truth, result["notes"])
        print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
