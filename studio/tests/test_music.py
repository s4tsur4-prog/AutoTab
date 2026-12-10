import copy
import unittest

from studio.music import (
    TUNINGS, assign_frets, export_ascii, positions_for_pitch,
    transpose_chord, transpose_key, transpose_notes,
)


def n(pitch, start=0, end=1, **extra):
    return {"midi": pitch, "start": start, "end": end, "confidence": 0.8, **extra}


class MusicTests(unittest.TestCase):
    def assert_valid_positions(self, notes, tuning="standard", capo=0, max_fret=24):
        for note in notes:
            if note["string"] is None:
                continue
            self.assertEqual(TUNINGS[tuning][note["string"] - 1] + capo + note["fret"], note["midi"])
            self.assertLessEqual(capo + note["fret"], max_fret)
        for i, first in enumerate(notes):
            for second in notes[i + 1:]:
                if first["string"] is not None and first["start"] < second["end"] and second["start"] < first["end"]:
                    self.assertNotEqual(first["string"], second["string"])

    def test_chord_transpose_preserves_qualities(self):
        self.assertEqual([transpose_chord(c, 2) for c in ["C", "Am", "F", "G"]], ["D", "Bm", "G", "A"])
        self.assertEqual(transpose_chord("Cmaj7/E", 2), "Dmaj7/F#")
        self.assertEqual(transpose_chord("Asus4", -2), "Gsus4")
        self.assertEqual(transpose_chord("C6/9", 2), "D6/9")
        self.assertEqual(transpose_chord("C", -2, prefer_flats=True), "Bb")
        self.assertEqual(transpose_chord("B♭m7/F", 2), "Cm7/G")
        self.assertEqual(transpose_chord("N.C.", 7), "N.C.")
        self.assertEqual(transpose_chord("Bb", 0), "Bb")

    def test_key_estimate_is_not_mutated(self):
        key = {"root": "A", "mode": "minor", "label": "Am", "confidence": 0.6}
        result = transpose_key(key, 2)
        self.assertEqual(result, {"root": "B", "mode": "minor", "label": "Bm", "confidence": 0.6})
        self.assertEqual(key["root"], "A")

    def test_c_major_chord_is_fully_playable(self):
        notes = [n(pitch) for pitch in [48, 52, 55, 60, 64]]
        result = assign_frets(notes)
        self.assertTrue(all(note["string"] is not None for note in result))
        self.assert_valid_positions(result)

    def test_sustained_string_is_reserved(self):
        # E2 only exists on the sixth string in standard tuning. The second
        # detection conflicts; a later E2 can reuse the string after release.
        notes = [n(40, 0, 3), n(40, 1, 2), n(40, 3, 4)]
        result = assign_frets(notes)
        self.assertEqual(len(result), 3)
        self.assertEqual(sum(note["string"] is None for note in result), 1)
        self.assertEqual(result[2]["string"], 6)
        self.assert_valid_positions(result)

    def test_chromatic_notes_and_original_timing_survive(self):
        notes = [n(pitch, i * 0.413, i * 0.413 + 0.25, id=f"n{i}") for i, pitch in enumerate([60, 61, 62, 63, 64])]
        original = copy.deepcopy(notes)
        result = assign_frets(notes)
        self.assertEqual(notes, original)
        self.assertEqual([note["midi"] for note in result], [60, 61, 62, 63, 64])
        self.assertEqual([note["start"] for note in result], [note["start"] for note in notes])
        self.assert_valid_positions(result)

    def test_capo_and_physical_fret_limit(self):
        result = assign_frets([n(43), n(88, 1, 2), n(89, 2, 3)], capo=3, max_fret=24)
        self.assertEqual((result[0]["string"], result[0]["fret"]), (6, 0))
        self.assertEqual((result[1]["string"], result[1]["fret"]), (1, 21))
        self.assertIsNone(result[2]["string"])
        self.assert_valid_positions(result, capo=3)

    def test_tuning_and_pitch_alternatives(self):
        self.assertEqual(positions_for_pitch(38, "drop_d"), [{"string": 6, "fret": 0}])
        self.assertEqual(positions_for_pitch(38, "standard"), [])
        self.assertIn({"string": 2, "fret": 5}, positions_for_pitch(64))
        self.assertIn({"string": 1, "fret": 0}, positions_for_pitch(64))

    def test_unplayable_notes_are_retained(self):
        notes = [n(20), n(100, 1, 2)]
        result = assign_frets(notes)
        self.assertEqual([note["midi"] for note in result], [20, 100])
        self.assertTrue(all(note["assignment_status"] == "unassigned" for note in result))
        self.assertTrue(all(note["warnings"] for note in result))

    def test_seven_simultaneous_notes_do_not_share_strings(self):
        result = assign_frets([n(pitch) for pitch in [40, 45, 50, 55, 59, 64, 67]])
        self.assertEqual(len(result), 7)
        self.assertEqual(sum(note["string"] is not None for note in result), 6)
        self.assert_valid_positions(result)

    def test_transpose_reassigns_and_keeps_pitch_bends(self):
        notes = [n(60, pitch_bends=[0, 0.2, 0.5], technique="slide")]
        result = transpose_notes(notes, 2, capo=2)
        self.assertEqual(result[0]["midi"], 62)
        self.assertEqual(notes[0]["midi"], 60)
        self.assertEqual(result[0]["pitch_bends"], [0, 0.2, 0.5])
        self.assertEqual(result[0]["technique"], "slide")
        self.assert_valid_positions(result, capo=2)

    def test_invalid_settings_and_notes_rejected(self):
        for kwargs in [{"capo": -1}, {"capo": 25}, {"max_fret": 40}, {"tuning": "unknown"}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                assign_frets([], **kwargs)
        for bad in [n(60, -1, 2), n(60, 2, 1), n(60.5), n(128), n(60, float("nan"), 2)]:
            with self.subTest(note=bad), self.assertRaises(ValueError):
                assign_frets([bad])

    def test_text_export_keeps_unassigned_notes_visible(self):
        notes = assign_frets([n(60, 0.123, 0.6), n(20, 1, 2)])
        exported = export_ascii(notes, "Latihan", 120)
        self.assertIn("Latihan", exported)
        self.assertIn("0.123", exported)
        self.assertIn("MIDI 20", exported)
        self.assertIn("120 BPM", exported)
        self.assertIn("6    |", exported)


if __name__ == "__main__":
    unittest.main()
