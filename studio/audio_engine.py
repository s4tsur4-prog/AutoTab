"""Audio analysis adapters for AutoTab Studio.

Models stay replaceable: Basic Pitch predicts pitches; Demucs isolates stems;
librosa supplies beat/chroma features.  Neither fingering nor playing technique
is inferred here.  All times are seconds relative to the selected audio clip.
Confidence fields are model/template scores, not calibrated accuracy estimates.
"""

from __future__ import annotations

import importlib.util
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Callable

import numpy as np


class AudioAnalysisError(RuntimeError):
    """A user-actionable failure of a requested analysis engine."""


Progress = Callable[[int, str], None]
PITCH_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
# Automatic output is deliberately a basic major/minor vocabulary. Audio
# harmonics can look like added sevenths; extended names remain editable in
# the separate music/editor layer instead of being overclaimed by this adapter.
CHORD_INTERVALS = {"": (0, 4, 7), "m": (0, 3, 7)}


def _dependency(name: str, message: str):
    try:
        return __import__(name)
    except (ImportError, OSError) as exc:
        raise AudioAnalysisError(message) from exc


def _notify(progress: Progress | None, percent: int, message: str) -> None:
    if progress is not None:
        progress(percent, message)


def _finite_float(value, default=0.0) -> float:
    try:
        value = float(value)
    except (ValueError, TypeError):
        return float(default)
    return value if math.isfinite(value) else float(default)


def _normalized_events(events, duration: float) -> list[dict]:
    """Convert Basic Pitch tuples without quantizing or imposing a musical key.

    Basic Pitch's note_creation.get_pitch_bends stores contour-bin offsets in
    units of 1/3 semitone. Keep both original offsets and explicit semitones;
    these are pitch contours, not proof of a guitar bend/slide technique.
    """
    result = []
    for event in events:
        start, end, pitch, amplitude, *tail = event
        raw_start, raw_end = _finite_float(start), _finite_float(end)
        start = max(0.0, raw_start)
        end = min(duration, raw_end)
        if start >= duration or end <= start:
            continue
        midi = int(pitch)
        if not 0 <= midi <= 127:
            continue
        score = float(np.clip(_finite_float(amplitude), 0.0, 1.0))
        raw_bends = [int(v) for v in tail[0]] if tail and tail[0] is not None else []
        contour_times = np.linspace(raw_start, raw_end, len(raw_bends))
        contours = [
            {"time": round(float(t), 5), "semitones": round(v / 3.0, 5)}
            for t, v in zip(contour_times, raw_bends) if start <= t <= end
        ]
        result.append({
            "id": f"note-{len(result) + 1}", "start": round(start, 5),
            "end": round(end, 5), "midi": midi, "velocity": max(1, round(score * 127)),
            "confidence": round(score, 5), "confidence_kind": "model_activation",
            "pitch_bends": contours, "pitch_bends_raw": raw_bends,
            "pitch_bends_raw_unit": "one_third_semitone",
            "technique": None, "status": "estimated", "source": "basic_pitch",
        })
    result.sort(key=lambda note: (note["start"], note["midi"], note["end"]))
    # Stable IDs follow chronological order rather than model traversal order.
    for index, note in enumerate(result, 1):
        note["id"] = f"note-{index}"
    return result


def _basic_pitch_notes(path: Path, duration: float, settings: dict) -> list[dict]:
    _dependency("onnxruntime", "Mesin ONNX belum tersedia. Jalankan pemasangan dependensi Studio terlebih dahulu.")
    package = _dependency("basic_pitch", "Basic Pitch belum tersedia. Jalankan pemasangan model transkripsi Studio terlebih dahulu.")
    try:
        import onnxruntime as ort
        from basic_pitch.inference import Model, predict
        model_path = Path(package.__file__).parent / "saved_models" / "icassp_2022" / "nmp.onnx"
        if not model_path.is_file():
            raise AudioAnalysisError("Berkas model Basic Pitch ONNX tidak ditemukan. Pasang ulang paket basic-pitch.")

        # Reuse Basic Pitch's public prediction API with a bounded ONNX session.
        # Explicit ONNX avoids loading TensorFlow even when it happens to exist.
        class CPUModel(Model):
            def __init__(self):
                options = ort.SessionOptions()
                options.intra_op_num_threads = max(1, min(4, int(os.getenv("STUDIO_ANALYSIS_THREADS", "2"))))
                options.inter_op_num_threads = 1
                self.model_type = Model.MODEL_TYPES.ONNX
                self.model = ort.InferenceSession(
                    str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
                )

        onset = float(settings.get("onset_threshold", 0.5))
        frame = float(settings.get("frame_threshold", 0.3))
        minimum_ms = float(settings.get("minimum_note_length_ms", 100.0))
        if not (0.05 <= onset <= 0.95 and 0.05 <= frame <= 0.95 and 20 <= minimum_ms <= 1000):
            raise AudioAnalysisError("Pengaturan sensitivitas nada tidak valid.")
        _, _, events = predict(
            str(path), model_or_model_path=CPUModel(),
            onset_threshold=onset, frame_threshold=frame,
            minimum_note_length=minimum_ms,
            # Preserve overlapping note contours in the JSON output.
            multiple_pitch_bends=True,
        )
        return _normalized_events(events, duration)
    except AudioAnalysisError:
        raise
    except Exception as exc:
        raise AudioAnalysisError(
            "Basic Pitch gagal membaca audio. Periksa dependensi ONNX dan coba bagian audio yang lebih pendek."
        ) from exc


def _pyin_notes(y: np.ndarray, sr: int, settings: dict) -> list[dict]:
    """Explicit, monophonic alternative; never an automatic model fallback."""
    librosa = _dependency("librosa", "Librosa belum terpasang.")
    hop = 256
    f0, voiced, probability = librosa.pyin(
        y, sr=sr, fmin=float(librosa.midi_to_hz(28)),
        fmax=float(librosa.midi_to_hz(96)), frame_length=2048, hop_length=hop,
    )
    midi = np.full(len(f0), -1, dtype=int)
    finite = np.isfinite(f0) & voiced
    midi[finite] = np.rint(librosa.hz_to_midi(f0[finite])).astype(int)
    events = []
    start = 0
    while start < len(midi):
        pitch = midi[start]
        end = start + 1
        while end < len(midi) and midi[end] == pitch:
            end += 1
        if pitch >= 0 and (end - start) * hop / sr >= 0.08:
            events.append((start * hop / sr, end * hop / sr, pitch,
                           float(np.nanmean(probability[start:end])), None))
        start = end
    notes = _normalized_events(events, len(y) / sr)
    for note in notes:
        note["source"] = "pyin_monophonic"
        note["confidence_kind"] = "voicing_score"
    return notes


def _separate(path: Path, work_dir: Path, duration: float, progress: Progress | None) -> list[dict]:
    if importlib.util.find_spec("demucs") is None:
        raise AudioAnalysisError(
            "Pemisahan instrumen belum tersedia. Pasang dependensi pemisahan Studio, atau pilih audio gitar tanpa pemisahan."
        )
    _notify(progress, 18, "Memisahkan gitar dan instrumen lain. Proses pertama dapat mengunduh model.")
    destination = work_dir / "separated"
    destination.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    thread_count = str(max(1, min(4, int(env.get("STUDIO_ANALYSIS_THREADS", "2")))))
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        env[name] = thread_count
    command = [
        sys.executable, "-m", "demucs.separate", "-n", "htdemucs_6s", "-d", "cpu",
        "-j", "1", "--shifts", "0", "--segment", "7", "--out", str(destination), str(path),
    ]
    log_path = work_dir / "separation.log"
    try:
        with log_path.open("w", encoding="utf-8") as log:
            completed = subprocess.run(
                command, env=env, stdout=log, stderr=subprocess.STDOUT,
                timeout=max(600, min(7200, int(duration * 90))), check=False,
            )
        if completed.returncode:
            raise AudioAnalysisError(
                "Pemisahan instrumen gagal. Periksa pemasangan Demucs, ruang penyimpanan, dan koneksi unduhan model."
            )
    except subprocess.TimeoutExpired as exc:
        raise AudioAnalysisError("Pemisahan melewati waktu proses. Pilih bagian lagu yang lebih pendek.") from exc
    stems_dir = destination / "htdemucs_6s" / path.stem
    stems = [{"name": name, "path": str(stems_dir / f"{name}.wav")}
             for name in ("guitar", "bass", "drums", "vocals", "piano", "other")
             if (stems_dir / f"{name}.wav").is_file()]
    if not any(item["name"] == "guitar" for item in stems):
        raise AudioAnalysisError("Demucs belum menghasilkan stem gitar. Periksa model htdemucs_6s.")
    return stems


def _chord_from_chroma(chroma: np.ndarray) -> tuple[str, float]:
    """Conservative template comparison. N means no supported chord evidence."""
    vector = np.asarray(chroma, dtype=float)
    if vector.shape != (12,) or not np.isfinite(vector).all() or np.max(vector) < 1e-8:
        return "N", 0.0
    vector = np.maximum(vector, 0)
    if np.count_nonzero(vector > 0.25 * np.max(vector)) < 3:
        return "N", 0.0
    vector = vector / max(float(np.linalg.norm(vector)), 1e-12)
    candidates = []
    for root, name in enumerate(PITCH_NAMES):
        for quality, intervals in CHORD_INTERVALS.items():
            template = np.zeros(12)
            template[[(root + interval) % 12 for interval in intervals]] = 1.0
            template /= np.linalg.norm(template)
            score = float(vector @ template)
            candidates.append((score, name + quality))
    candidates.sort(reverse=True)
    best, label = candidates[0]
    margin = best - candidates[1][0]
    # Require both evidence and some separation from the runner-up.
    # Competing major/minor interpretations can remain ambiguous (e.g. the
    # pitch set C/E/G/B contains both a C-major and an E-minor triad).
    if best < 0.72 or margin < 0.015:
        return "N", 0.0
    confidence = np.clip((best - 0.5) / 0.5, 0, 1) * np.clip((margin + 0.02) / 0.16, 0, 1)
    return label, round(float(confidence), 5)


def _key_from_chroma(chroma: np.ndarray) -> dict | None:
    vector = np.asarray(chroma, dtype=float)
    if vector.shape != (12,) or not np.isfinite(vector).all() or np.max(vector) < 1e-8:
        return None
    # A lone chord or note gives insufficient evidence for a global key.
    if np.count_nonzero(vector > np.max(vector) * 0.12) < 4 or np.std(vector) < 1e-9:
        return None
    profiles = {
        "major": np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]),
        "minor": np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]),
    }
    candidates = []
    for mode, profile in profiles.items():
        for root in range(12):
            correlation = float(np.corrcoef(vector, np.roll(profile, root))[0, 1])
            candidates.append((correlation, root, mode))
    candidates.sort(reverse=True)
    score, root, mode = candidates[0]
    margin = score - candidates[1][0]
    if score < 0.45 or margin < 0.02:
        return None
    confidence = float(np.clip(score, 0, 1) * np.clip(margin / 0.25, 0, 1))
    return {"root": PITCH_NAMES[root], "mode": mode,
            "label": PITCH_NAMES[root] + ("m" if mode == "minor" else ""),
            "confidence": round(confidence, 5), "confidence_kind": "profile_similarity",
            "status": "estimated"}


def _beat_analysis(y: np.ndarray, sr: int, librosa) -> tuple[float | None, list[float]]:
    if len(y) / sr < 2.0:
        return None, []
    hop = 512
    onset = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
    if not len(onset) or np.max(onset) < 0.05 or np.std(onset) < 0.01:
        return None, []
    peaks = librosa.onset.onset_detect(onset_envelope=onset, sr=sr, hop_length=hop)
    if len(peaks) < 4:
        return None, []
    tempo, times = librosa.beat.beat_track(
        onset_envelope=onset, sr=sr, hop_length=hop, units="time", trim=False,
    )
    bpm = float(np.asarray(tempo).reshape(-1)[0]) if np.size(tempo) else 0.0
    beats = [round(float(t), 5) for t in times if 0 <= t <= len(y) / sr]
    if len(beats) < 4 or not 20 <= bpm <= 360:
        return None, []
    return round(bpm, 2), beats


def _harmonic_analysis(y: np.ndarray, sr: int, duration: float, beats: list[float], librosa):
    hop = 512
    # Harmonic/percussive separation reduces transient contamination. CQT uses
    # musical frequency spacing; CENS normalizes loudness differences between
    # chord voices and smooths rapid changes. The default CENS smoothing spans
    # about one second at this hop size: displayed boundaries are approximate.
    # Features remain independent of predicted tablature and of the key label.
    harmonic = librosa.effects.harmonic(y)
    chroma = librosa.feature.chroma_cens(
        y=harmonic, sr=sr, hop_length=hop, n_octaves=6,
        fmin=float(librosa.note_to_hz("C2")), bins_per_octave=36,
    )
    energy = librosa.feature.rms(y=harmonic, frame_length=4096, hop_length=hop)[0]
    if chroma.shape[1] != len(energy):
        length = min(chroma.shape[1], len(energy))
        chroma, energy = chroma[:, :length], energy[:length]
    key = _key_from_chroma(np.average(chroma, axis=1, weights=energy + 1e-12))
    boundaries = [0.0]
    # Beat map segments aid chord display only: original note timings are retained.
    boundaries += [t for t in beats if 0.15 <= t <= duration - 0.15] if beats else list(np.arange(1.0, duration, 1.0))
    boundaries += [duration]
    boundaries = sorted(set(boundaries))
    chords = []
    rms_threshold = max(1e-5, float(np.max(energy)) * 0.025)
    for start, end in zip(boundaries, boundaries[1:]):
        left = min(chroma.shape[1] - 1, max(0, int(start * sr / hop)))
        right = min(chroma.shape[1], max(left + 1, int(math.ceil(end * sr / hop))))
        weights = energy[left:right]
        if not len(weights) or float(np.mean(weights)) < rms_threshold:
            label, score = "N", 0.0
        else:
            segment = np.average(chroma[:, left:right], axis=1, weights=weights + 1e-12)
            label, score = _chord_from_chroma(segment)
        if chords and chords[-1]["label"] == label:
            previous = chords[-1]
            old_length = previous["end"] - previous["start"]
            previous["confidence"] = round((previous["confidence"] * old_length + score * (end - start)) / (end - previous["start"]), 5)
            previous["end"] = round(end, 5)
        else:
            chords.append({"id": f"chord-{len(chords) + 1}", "start": round(start, 5),
                           "end": round(end, 5), "label": label, "confidence": score,
                           "confidence_kind": "template_similarity", "status": "estimated", "source": "chroma"})
    return chords, key


def analyze_audio(audio_path: Path, work_dir: Path, settings: dict, progress: Progress | None = None) -> dict:
    """Analyze a prepared clip using the requested real engines.

    ``settings['engine']`` defaults to ``basic_pitch``; ``pyin`` explicitly opts
    into monophonic estimation. ``separate`` requests six-stem Demucs separation.
    Fret assignment belongs to the independent music module.
    """
    path, work_dir = Path(audio_path).resolve(), Path(work_dir).resolve()
    if not path.is_file():
        raise AudioAnalysisError("Berkas audio tidak ditemukan.")
    work_dir.mkdir(parents=True, exist_ok=True)
    librosa = _dependency("librosa", "Pustaka analisis audio belum tersedia. Jalankan pemasangan Studio terlebih dahulu.")
    _notify(progress, 12, "Membaca bagian audio yang dipilih.")
    try:
        y, sr = librosa.load(str(path), sr=22050, mono=True)
    except Exception as exc:
        raise AudioAnalysisError("Audio tidak dapat dibaca. Coba berkas WAV, MP3, M4A, atau FLAC yang valid.") from exc
    if not len(y) or not np.isfinite(y).all():
        raise AudioAnalysisError("Audio kosong atau berisi sampel yang tidak valid.")
    duration = len(y) / sr
    engine = settings.get("engine", "basic_pitch")
    if engine not in {"basic_pitch", "pyin"}:
        raise AudioAnalysisError("Mesin transkripsi tidak dikenali.")
    warnings = [
        "Hasil nada, chord, dan posisi bermain merupakan perkiraan yang dapat dikoreksi.",
        "Skor model menunjukkan kekuatan deteksi, bukan persentase ketepatan.",
    ]
    analysis = {
        "duration": round(duration, 5), "bpm": None, "beats": [], "key": None,
        "notes": [], "chords": [], "warnings": warnings, "stems": [],
        "engines": {"notes": "Basic Pitch / ONNX" if engine == "basic_pitch" else "pYIN / monofonik",
                    "chords": "CQT-CENS / mayor-minor", "tempo": "librosa / beat tracking",
                    "separation": "none"},
        "chord_vocabulary": "major_minor", "chord_timing": "approximate_smoothed",
        "tempo_source": "librosa", "tempo_status": "estimated",
        "tone": {"status": "not_estimated", "message": "Efek, amplifier, dan kabinet belum diidentifikasi otomatis."},
    }
    if float(np.max(np.abs(y))) < 1e-6:
        warnings.append("Bagian yang dipilih hening; tidak ada nada, chord, atau BPM yang dapat dibaca.")
        analysis["engines"]["notes"] = "not_run_silence"
        _notify(progress, 90, "Bagian audio hening.")
        return analysis
    stems = _separate(path, work_dir, duration, progress) if settings.get("separate", False) else []
    analysis["stems"] = stems
    note_path = path
    if stems:
        note_path = Path(next(item["path"] for item in stems if item["name"] == "guitar"))
        analysis["engines"]["separation"] = "Demucs / htdemucs_6s"
        warnings.append("Stem gitar dapat masih memuat suara instrumen lain atau kehilangan detail permainan.")
    else:
        warnings.append("Tanpa pemisahan instrumen, model membaca seluruh audio. Gunakan rekaman gitar untuk hasil yang lebih mudah diperiksa.")

    _notify(progress, 52, "Membaca nada gitar dengan model transkripsi.")
    if engine == "basic_pitch":
        analysis["notes"] = _basic_pitch_notes(note_path, duration, settings)
    else:
        note_y, _ = librosa.load(str(note_path), sr=sr, mono=True)
        analysis["notes"] = _pyin_notes(note_y, sr, settings)
        warnings.append("Mode pYIN hanya untuk melodi satu nada; chord bersamaan tidak ditranskripsi secara polifonik.")
    if not analysis["notes"]:
        warnings.append("Tidak ada nada yang melewati ambang deteksi. Coba bagian dengan gitar lebih jelas.")

    _notify(progress, 74, "Mengukur ketukan dan membaca perkiraan chord.")
    analysis["bpm"], analysis["beats"] = _beat_analysis(y, sr, librosa)
    if analysis["bpm"] is None:
        warnings.append("Ketukan belum cukup jelas untuk memperkirakan BPM; tempo dapat diisi saat koreksi.")
    else:
        warnings.append("BPM adalah perkiraan dan dapat keliru pada ritme sinkop atau audio tanpa drum. Periksa ketukan; koreksi tempo jika perlu.")
    harmonic_y = y
    if stems:
        tracks = []
        for item in stems:
            if item["name"] in {"guitar", "piano", "other"}:
                samples, _ = librosa.load(item["path"], sr=sr, mono=True)
                samples = np.pad(samples[:len(y)], (0, max(0, len(y) - len(samples))))
                tracks.append(samples)
        if tracks:
            harmonic_y = np.sum(tracks, axis=0)
    analysis["chords"], analysis["key"] = _harmonic_analysis(harmonic_y, sr, duration, analysis["beats"], librosa)
    warnings.append("Chord otomatis terbatas pada bentuk dasar mayor/minor. Chord 7, sus, dan bentuk lain dapat ditambahkan melalui editor.")
    warnings.append("Batas waktu chord merupakan perkiraan yang diperhalus. Melodi solo belum tentu cukup untuk menentukan chord pengiring.")
    if analysis["key"] is None:
        warnings.append("Nada dasar belum cukup jelas; pilih nada dasar secara manual jika sudah diketahui.")
    if any(chord["label"] == "N" for chord in analysis["chords"]):
        warnings.append("N menandai bagian hening atau chord yang belum cukup jelas untuk diberi nama.")
    _notify(progress, 90, "Hasil analisis selesai; menyiapkan tab dan pemutar.")
    return analysis
