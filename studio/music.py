"""Deterministic guitar fingering, chord transposition and text export.

The optimizer proposes playable positions; it does not identify a performer's
original fingering.  Timing, pitches, confidence and technique labels are never
silently corrected.  Frets are relative to the capo, strings run from 1 (high)
to 6 (low), and max_fret is the instrument's physical last fret.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import math
import re
from typing import Any


TUNINGS: dict[str, tuple[int, ...]] = {
    "standard": (64, 59, 55, 50, 45, 40),
    "drop_d": (64, 59, 55, 50, 45, 38),
    "d_standard": (62, 57, 53, 48, 43, 38),
    "half_step_down": (63, 58, 54, 49, 44, 39),
}
SHARP_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
FLAT_NAMES = ("C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B")
_NOTE_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_ROOT_RE = re.compile(r"^([A-Ga-g])([#b♯♭]?)(.*)$")
_BASS_RE = re.compile(r"^([A-Ga-g])([#b♯♭]?)$")
_NO_CHORD = {"", "N", "NC", "N.C.", "N.C", "X", "?", "—", "-"}
_OUT_OF_RANGE = "Nada berada di luar jangkauan gitar dengan tuning dan capo ini."
_UNRESOLVED = "Posisi belum ditemukan tanpa benturan senar atau rentang jari terlalu lebar."
_POSITION_WARNINGS = {_OUT_OF_RANGE, _UNRESOLVED}


def _integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} harus berupa bilangan bulat.")
    return value


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} harus berupa angka.")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} harus berupa angka terbatas.")
    return result


def validate_settings(tuning: str = "standard", capo: int = 0, max_fret: int = 24) -> tuple[int, ...]:
    """Return open pitches in string order, including the capo offset."""
    if tuning not in TUNINGS:
        raise ValueError(f"Tuning tidak dikenal: {tuning}.")
    capo = _integer(capo, "Capo")
    max_fret = _integer(max_fret, "Fret maksimum")
    if not 0 <= max_fret <= 36:
        raise ValueError("Fret maksimum harus berada antara 0 dan 36.")
    if not 0 <= capo <= min(max_fret, 12):
        raise ValueError("Capo harus berada antara 0 dan 12 dan tidak melewati fret terakhir.")
    return tuple(pitch + capo for pitch in TUNINGS[tuning])


def _validated_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(notes, list):
        raise ValueError("Daftar nada harus berupa list.")
    result = []
    for index, original in enumerate(notes):
        if not isinstance(original, dict):
            raise ValueError(f"Nada {index + 1} harus berupa objek.")
        note = deepcopy(original)
        pitch = _integer(note.get("midi"), f"MIDI nada {index + 1}")
        if not 0 <= pitch <= 127:
            raise ValueError("Nomor MIDI harus berada antara 0 dan 127.")
        start = _number(note.get("start"), f"Awal nada {index + 1}")
        end = _number(note.get("end"), f"Akhir nada {index + 1}")
        if start < 0 or end <= start:
            raise ValueError("Waktu nada harus memenuhi 0 <= awal < akhir.")
        if "confidence" in note and note["confidence"] is not None:
            confidence = _number(note["confidence"], "Keyakinan nada")
            if not 0 <= confidence <= 1:
                raise ValueError("Keyakinan nada harus berada antara 0 dan 1.")
        note.setdefault("id", f"note-{index + 1}")
        result.append(note)
    return result


def positions_for_pitch(midi: int, tuning: str = "standard", capo: int = 0, max_fret: int = 24) -> list[dict[str, int]]:
    """List pitch-equivalent positions, independent of neighbouring notes."""
    midi = _integer(midi, "MIDI")
    if not 0 <= midi <= 127:
        raise ValueError("Nomor MIDI harus berada antara 0 dan 127.")
    opens = validate_settings(tuning, capo, max_fret)
    return [
        {"string": string, "fret": midi - open_pitch}
        for string, open_pitch in enumerate(opens, 1)
        if 0 <= midi - open_pitch <= max_fret - capo
    ]


@dataclass(frozen=True, slots=True)
class _History:
    index: int
    position: tuple[int, int] | None
    previous: "_History | None"


@dataclass(frozen=True, slots=True)
class _State:
    cost: float
    occupied: tuple[tuple[float, int] | None, ...]
    hand: float
    last_string: int
    history: _History | None


def assign_frets(
    notes: list[dict[str, Any]],
    tuning: str = "standard",
    capo: int = 0,
    max_fret: int = 24,
    *,
    max_span: int = 5,
    beam_width: int = 48,
) -> list[dict[str, Any]]:
    """Propose positions using a bounded beam over the entire note sequence.

    Sustained notes reserve their strings until their original end times.  A
    maximum span limits fretted (not open) notes that sound simultaneously.
    Unplayable notes remain in the result with null string/fret and a warning.
    Alternatives are pitch-equivalent positions, not promises that a complete
    alternate voicing is feasible. The input order and original fields survive.
    """
    opens = validate_settings(tuning, capo, max_fret)
    max_span = _integer(max_span, "Rentang jari")
    beam_width = _integer(beam_width, "Lebar pencarian")
    if not 1 <= max_span <= 12 or not 1 <= beam_width <= 256:
        raise ValueError("Rentang jari atau lebar pencarian berada di luar batas.")
    result = _validated_notes(notes)
    if not result:
        return []
    candidates: dict[int, list[tuple[int, int]]] = {}
    for index, note in enumerate(result):
        candidates[index] = [
            (string, note["midi"] - open_pitch)
            for string, open_pitch in enumerate(opens, 1)
            if 0 <= note["midi"] - open_pitch <= max_fret - capo
        ]
    # High pitches are less flexible, so allocate those first within a chord.
    order = sorted(range(len(result)), key=lambda i: (result[i]["start"], -result[i]["midi"], i))
    beam = [_State(0.0, (None,) * 6, 0.0, 0, None)]
    for index in order:
        note = result[index]
        start, end = float(note["start"]), float(note["end"])
        expanded: dict[tuple[Any, ...], _State] = {}
        for state in beam:
            occupied = tuple(
                held if held is not None and held[0] > start + 1e-7 else None
                for held in state.occupied
            )
            held_frets = [held[1] for held in occupied if held is not None and held[1] > 0]
            choices: list[tuple[int, int] | None] = [None]
            for string, fret in candidates[index]:
                if occupied[string - 1] is not None:
                    continue
                frets = held_frets + ([fret] if fret > 0 else [])
                if frets and max(frets) - min(frets) > max_span:
                    continue
                choices.append((string, fret))
            for choice in choices:
                next_occupied = list(occupied)
                if choice is None:
                    confidence = float(note.get("confidence") or 0)
                    # Never discard a detection; prefer assigning more notes.
                    cost = state.cost + 1000.0 + confidence
                    hand, last_string = state.hand, state.last_string
                else:
                    string, fret = choice
                    next_occupied[string - 1] = (end, fret)
                    frets = held_frets + ([fret] if fret > 0 else [])
                    hand = (min(frets) + max(frets)) / 2.0 if frets else state.hand
                    movement = abs(hand - state.hand) if fret > 0 else 0.0
                    jump = abs(string - state.last_string) if state.last_string else 0
                    span = max(frets) - min(frets) if frets else 0
                    cost = state.cost + 0.5 * movement + 0.12 * jump + 0.035 * fret + 0.09 * span
                    last_string = string
                new_state = _State(
                    cost, tuple(next_occupied), hand, last_string,
                    _History(index, choice, state.history),
                )
                # Equivalent future states only need the best preceding path.
                state_key = (new_state.occupied, new_state.hand, new_state.last_string)
                incumbent = expanded.get(state_key)
                if incumbent is None or cost < incumbent.cost:
                    expanded[state_key] = new_state
        beam = sorted(expanded.values(), key=lambda state: state.cost)[:beam_width]
    best = min(beam, key=lambda state: state.cost)
    chosen: dict[int, tuple[int, int] | None] = {}
    history = best.history
    while history is not None:
        chosen[history.index] = history.position
        history = history.previous
    for index, note in enumerate(result):
        choice = chosen[index]
        existing_warnings = note.get("warnings", [])
        if not isinstance(existing_warnings, list):
            existing_warnings = [str(existing_warnings)]
        note["warnings"] = [
            warning for warning in existing_warnings
            if not (isinstance(warning, str) and warning in _POSITION_WARNINGS)
        ]
        note["alternatives"] = [
            {"string": string, "fret": fret}
            for string, fret in sorted(candidates[index], key=lambda item: (item != choice, item[1], item[0]))
        ]
        if choice is None:
            note["string"], note["fret"] = None, None
            note["assignment_status"] = "unassigned"
            note["warnings"].append(_OUT_OF_RANGE if not candidates[index] else _UNRESOLVED)
        else:
            note["string"], note["fret"] = choice
            note["assignment_status"] = "estimated"
        note["position_source"] = "optimizer"
    return result


def _shift_root(letter: str, accidental: str, semitones: int, prefer_flats: bool) -> str:
    pitch_class = _NOTE_CLASSES[letter.upper()] + {"#": 1, "♯": 1, "b": -1, "♭": -1, "": 0}[accidental]
    names = FLAT_NAMES if prefer_flats else SHARP_NAMES
    return names[(pitch_class + semitones) % 12]


def transpose_chord(label: str, semitones: int, prefer_flats: bool = False) -> str:
    """Transpose root and slash bass while retaining the chord quality."""
    semitones = _integer(semitones, "Transpose")
    if not isinstance(label, str):
        raise ValueError("Nama chord harus berupa teks.")
    label = label.strip()
    if label.upper() in _NO_CHORD:
        return label
    match = _ROOT_RE.fullmatch(label)
    if match is None:
        raise ValueError(f"Nama chord tidak dikenal: {label}.")
    if semitones % 12 == 0:
        return label
    letter, accidental, suffix = match.groups()
    if "/" in suffix:
        quality, bass = suffix.rsplit("/", 1)
        bass_match = _BASS_RE.fullmatch(bass)
        if bass_match:
            suffix = quality + "/" + _shift_root(*bass_match.groups(), semitones, prefer_flats)
    return _shift_root(letter, accidental, semitones, prefer_flats) + suffix


def transpose_key(key: dict[str, Any] | None, semitones: int) -> dict[str, Any] | None:
    """Return a transposed key estimate, retaining mode and confidence."""
    semitones = _integer(semitones, "Transpose")
    if key is None:
        return None
    if not isinstance(key, dict):
        raise ValueError("Kunci harus berupa objek.")
    result = deepcopy(key)
    root = result.get("root")
    if not root:
        return result
    result["root"] = transpose_chord(root, semitones)
    mode = str(result.get("mode", "major")).lower()
    label = result.get("label")
    result["label"] = transpose_chord(label, semitones) if label else result["root"] + ("m" if mode in {"minor", "min", "m"} else "")
    return result


def transpose_notes(
    notes: list[dict[str, Any]], semitones: int, tuning: str = "standard", capo: int = 0, max_fret: int = 24,
) -> list[dict[str, Any]]:
    """Apply a semitone delta to pitches, then find positions for the result.

    The delta is relative to the provided notes. Callers offering an absolute
    target transposition should use their immutable source or calculate the
    change from the previously applied offset. Relative pitch bends survive.
    """
    semitones = _integer(semitones, "Transpose")
    copied = _validated_notes(notes)
    for note in copied:
        note["midi"] += semitones
        if not 0 <= note["midi"] <= 127:
            raise ValueError("Transpose membuat nada berada di luar rentang MIDI.")
    return assign_frets(copied, tuning=tuning, capo=capo, max_fret=max_fret)


def export_ascii(notes: list[dict[str, Any]], title: str = "AutoTab Studio", bpm: float | None = None) -> str:
    """Export a time-aligned plain-text tab without quantizing note timing."""
    checked = _validated_notes(notes)
    title = str(title).replace("\r", " ").replace("\n", " ")
    lines = [title, "Posisi merupakan saran; angka fret dihitung relatif terhadap capo."]
    if bpm is not None:
        bpm_number = _number(bpm, "BPM")
        if bpm_number <= 0:
            raise ValueError("BPM harus lebih besar dari nol.")
        lines.append(f"Tempo: {bpm_number:g} BPM (perkiraan)")
    lines.append("Waktu menunjukkan detik; jarak kolom bukan notasi panjang nada.")
    if not checked:
        return "\n".join(lines + ["", "Belum ada nada.", ""])
    groups: dict[float, list[dict[str, Any]]] = {}
    for note in checked:
        groups.setdefault(round(float(note["start"]), 3), []).append(note)
    ordered = sorted(groups)
    for block_start in range(0, len(ordered), 12):
        times = ordered[block_start:block_start + 12]
        width = max(6, max(len(f"{time:.3f}") + 1 for time in times))
        lines.append("")
        lines.append("detik " + "".join(f"{time:.3f}".center(width) for time in times))
        for string in range(1, 7):
            cells = []
            for time in times:
                frets = [str(note["fret"]) for note in groups[time] if note.get("string") == string and note.get("fret") is not None]
                value = ",".join(frets) if frets else ""
                cells.append(value.center(width, "-"))
            lines.append(f"{string}    |" + "".join(cells) + "|")
    unassigned = [note for note in checked if note.get("string") is None or note.get("fret") is None]
    if unassigned:
        lines.extend(["", "Nada yang belum mendapat posisi:"])
        for note in unassigned:
            lines.append(f"- {note['id']}: {float(note['start']):.3f}s, MIDI {note['midi']}")
    techniques = [note for note in checked if note.get("technique")]
    if techniques:
        lines.extend(["", "Penanda teknik yang tersimpan:"])
        for note in techniques:
            lines.append(f"- {note['id']}: {note['technique']}")
    return "\n".join(lines) + "\n"
