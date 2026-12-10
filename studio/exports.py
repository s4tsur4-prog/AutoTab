"""Interoperable note export; exact source timing is preserved in MIDI."""
import io


def midi_bytes(analysis: dict) -> bytes:
    import pretty_midi
    midi = pretty_midi.PrettyMIDI(initial_tempo=analysis.get("bpm") or 120)
    instrument = pretty_midi.Instrument(program=24, name="Guitar transcription")
    for note in analysis.get("notes", []):
        velocity = note.get("velocity", 90)
        if isinstance(velocity, float) and 0 <= velocity <= 1:
            velocity *= 127
        instrument.notes.append(pretty_midi.Note(
            velocity=max(1, min(127, int(velocity))), pitch=int(note["midi"]),
            start=float(note["start"]), end=float(note["end"]),
        ))
    midi.instruments.append(instrument)
    stream = io.BytesIO()
    midi.write(stream)
    return stream.getvalue()
