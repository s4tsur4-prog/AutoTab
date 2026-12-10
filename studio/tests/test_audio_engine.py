"""Checks for musically significant audio-analysis behavior.

The model smoke check is opt-in because it requires the model dependencies. A
synthetic fixture checks plumbing; it is never evidence of real-song accuracy.
"""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audio_engine import (
    AudioAnalysisError, _chord_from_chroma, _key_from_chroma, _normalized_events,
    analyze_audio,
)


def write_pcm(path: Path, samples: np.ndarray, sr: int = 22050) -> None:
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(sr)
        output.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


class EventConversionTests(unittest.TestCase):
    def test_preserves_chromatic_pitch_and_expressive_timing(self):
        notes = _normalized_events([(0.137, 0.819, 66, 0.19, None)], 2.0)
        self.assertEqual(notes[0]["midi"], 66)  # F-sharp stays even if a later key estimate is C.
        self.assertEqual(notes[0]["start"], 0.137)
        self.assertEqual(notes[0]["end"], 0.819)
        self.assertEqual(notes[0]["confidence_kind"], "model_activation")

    def test_pitch_contours_are_not_playing_techniques(self):
        note = _normalized_events([(0.1, 0.5, 64, 0.7, [0, 1, 3])], 1.0)[0]
        self.assertIsNone(note["technique"])
        self.assertEqual(note["pitch_bends_raw"], [0, 1, 3])
        self.assertEqual(note["pitch_bends"][-1]["semitones"], 1.0)
        self.assertAlmostEqual(note["pitch_bends"][1]["semitones"], 1 / 3, places=4)

    def test_notes_clipped_to_audio_not_to_beat_grid(self):
        notes = _normalized_events([(-0.1, 0.3, 60, 0.9, None), (0.9, 1.4, 65, 0.7, None), (1.5, 2, 62, 0.5, None)], 1.0)
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0]["start"], 0)
        self.assertEqual(notes[1]["end"], 1.0)

    def test_polyphonic_notes_remain_separate(self):
        notes = _normalized_events([(0.13, 0.71, 64, 0.8, None), (0.13, 0.93, 60, 0.7, None)], 1.0)
        self.assertEqual([note["midi"] for note in notes], [60, 64])
        self.assertEqual(len({note["id"] for note in notes}), 2)


class ChromaTests(unittest.TestCase):
    def vector(self, intervals):
        result = np.zeros(12)
        result[intervals] = 1.0
        return result

    def test_major_minor_patterns(self):
        examples = [("C", [0, 4, 7]), ("Am", [9, 0, 4]), ("G", [7, 11, 2]), ("F#m", [6, 9, 1])]
        for label, intervals in examples:
            with self.subTest(label=label):
                found, score = _chord_from_chroma(self.vector(intervals))
                self.assertEqual(found, label)
                self.assertGreater(score, 0)

    def test_silence_and_single_pitch_do_not_invent_chord(self):
        self.assertEqual(_chord_from_chroma(np.zeros(12)), ("N", 0.0))
        self.assertEqual(_chord_from_chroma(self.vector([4])), ("N", 0.0))

    def test_ambiguous_pitch_set_is_not_forced_to_unique_name(self):
        # Cmaj7 contains equal C-major and E-minor triads; the restricted
        # automatic vocabulary cannot assert its full extended chord name.
        self.assertEqual(_chord_from_chroma(self.vector([0, 4, 7, 11])), ("N", 0.0))

    def test_extended_chord_is_only_a_basic_harmony_estimate(self):
        label, _ = _chord_from_chroma(self.vector([7, 11, 2, 5]))
        self.assertEqual(label, "G")  # automatic vocabulary deliberately omits 7.

    def test_lone_chord_does_not_force_global_key(self):
        self.assertIsNone(_key_from_chroma(self.vector([0, 4, 7])))
        self.assertIsNone(_key_from_chroma(np.zeros(12)))
        self.assertIsNone(_key_from_chroma(np.ones(12)))

    def test_distinct_major_profile_identifies_key(self):
        profile = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        key = _key_from_chroma(profile)
        self.assertIsNotNone(key)
        self.assertEqual(key["label"], "C")


@unittest.skipUnless(importlib.util.find_spec("librosa"), "Optional audio dependencies not installed")
class AudioFeatureTests(unittest.TestCase):
    def test_cens_chords_resist_guitar_harmonics_in_several_registers(self):
        import librosa
        from audio_engine import _harmonic_analysis
        sr = 22050
        time = np.arange(sr * 3) / sr
        cases = [("C", [48, 52, 55]), ("Am", [45, 48, 52]),
                 ("F#", [42, 46, 49]), ("D#", [51, 55, 58])]
        for expected, pitches in cases:
            with self.subTest(chord=expected):
                audio = sum(sum(np.sin(2 * np.pi * (440 * 2 ** ((pitch - 69) / 12)) * h * time) / h
                                for h in range(1, 5)) for pitch in pitches) / len(pitches) / 4
                chords, _ = _harmonic_analysis(audio, sr, 3.0, [], librosa)
                self.assertEqual([chord["label"] for chord in chords], [expected])

    def test_cens_single_harmonic_pitch_does_not_become_a_chord(self):
        import librosa
        from audio_engine import _harmonic_analysis
        sr = 22050
        time = np.arange(sr * 3) / sr
        frequency = float(librosa.midi_to_hz(48))
        audio = sum(np.sin(2 * np.pi * frequency * h * time) / h for h in range(1, 5)) / 4
        chords, _ = _harmonic_analysis(audio, sr, 3.0, [], librosa)
        self.assertTrue(all(chord["label"] == "N" for chord in chords))

    def test_silent_audio_has_no_fabricated_bpm_or_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "silence.wav"
            write_pcm(path, np.zeros(22050 * 2))
            result = analyze_audio(path, Path(directory), {"separate": False})
            self.assertEqual(result["notes"], [])
            self.assertIsNone(result["bpm"])
            self.assertIsNone(result["key"])
            self.assertEqual(result["engines"]["notes"], "not_run_silence")

    def test_regular_clicks_support_measured_tempo(self):
        import librosa
        from audio_engine import _beat_analysis
        sr = 22050
        signal = librosa.clicks(times=np.arange(0.5, 8.0, 0.5), sr=sr, length=sr * 8)
        bpm, beats = _beat_analysis(signal, sr, librosa)
        self.assertIsNotNone(bpm)
        self.assertLess(abs(bpm - 120), 5)
        self.assertGreater(len(beats), 8)

    def test_sustained_tone_does_not_invent_tempo(self):
        import librosa
        from audio_engine import _beat_analysis
        sr = 22050
        time = np.arange(sr * 4) / sr
        bpm, beats = _beat_analysis(0.4 * np.sin(2 * math.pi * 440 * time), sr, librosa)
        self.assertIsNone(bpm)
        self.assertEqual(beats, [])


if __name__ == "__main__":
    unittest.main()
