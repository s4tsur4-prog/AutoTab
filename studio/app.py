"""Local-first API for audio analysis, editable tablature and practice playback."""
from __future__ import annotations

import copy
import importlib.util
import json
import logging
import math
import os
import secrets
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .demos import create_demo
from .exports import midi_bytes
from .music import TUNINGS, assign_frets, export_ascii, positions_for_pitch, transpose_chord, transpose_key, transpose_notes, validate_settings
from .sources import EXTENSIONS, SourceError, download_youtube, prepare_clip, shifted_audio, youtube_url
from .storage import ProjectStore, now

LOG = logging.getLogger("autotab.studio")
STATIC = Path(__file__).parent / "static"
TECHNIQUES = {None, "picked", "slap", "slide", "hammer_on", "pull_off", "bend", "vibrato", "palm_mute", "tapping", "harmonic"}


def capabilities() -> dict:
    return {
        "ffmpeg": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
        "basic_pitch": bool(importlib.util.find_spec("basic_pitch") and importlib.util.find_spec("onnxruntime")),
        "demucs": bool(importlib.util.find_spec("demucs") and importlib.util.find_spec("torch")),
        "youtube": bool(importlib.util.find_spec("yt_dlp")),
    }


def finite(value, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool):
        raise HTTPException(422, f"{label} harus berupa angka.")
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise HTTPException(422, f"{label} harus berupa angka.") from None
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise HTTPException(422, f"{label} harus antara {minimum:g} dan {maximum:g}.")
    return value


def integer(value, label: str, minimum: int, maximum: int) -> int:
    number = finite(value, label, minimum, maximum)
    if number != int(number):
        raise HTTPException(422, f"{label} harus berupa bilangan bulat.")
    return int(number)


def create_app(data_root: Path | None = None, analyzer=None, api_token: str | None = None) -> FastAPI:
    root = data_root or Path(os.environ.get("STUDIO_DATA_DIR", str(Path.home() / ".local/share/autotab-studio")))
    store = ProjectStore(root)
    token = os.environ.get("STUDIO_ACCESS_TOKEN", "") if api_token is None else api_token
    max_upload = int(os.environ.get("STUDIO_MAX_UPLOAD_MB", "200")) * 1024 * 1024
    max_duration = int(os.environ.get("STUDIO_MAX_DURATION", "900"))
    sessions: dict[str, float] = {}
    audio_lock = threading.Lock()
    jobs = ThreadPoolExecutor(max_workers=1, thread_name_prefix="guitar-analysis")

    @asynccontextmanager
    async def lifespan(app):
        store.recover_interrupted()
        yield
        jobs.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="AutoTab Studio", version=__version__, lifespan=lifespan)
    app.state.store = store
    app.state.jobs = jobs

    @app.middleware("http")
    async def protect(request: Request, call_next):
        path = request.url.path
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc.lower() != request.headers.get("host", "").lower():
                return JSONResponse({"detail": "Permintaan harus berasal dari aplikasi ini."}, status_code=403)
        if path.startswith("/api/") and path not in ("/api/status", "/api/session") and token:
            session = request.cookies.get("studio_session", "")
            bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
            cookie_ok = sessions.get(session, 0) > time.time()
            if not cookie_ok and not secrets.compare_digest(bearer.encode(), token.encode()):
                return JSONResponse({"detail": "Masukkan kode akses aplikasi."}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def get_project(project_id: str) -> dict:
        try:
            return store.read(project_id)
        except KeyError:
            raise HTTPException(404, "Proyek tidak ditemukan.") from None

    def editable(project_id: str, payload: dict) -> dict:
        try:
            json.dumps(payload, allow_nan=False)
        except (ValueError, TypeError):
            raise HTTPException(422, "Data koreksi mengandung angka yang tidak valid.") from None
        project = get_project(project_id)
        if project["status"] != "ready":
            raise HTTPException(409, "Tunggu analisis selesai sebelum mengubah hasil.")
        if payload.get("revision") != project["revision"]:
            raise HTTPException(409, "Hasil telah berubah. Muat ulang proyek sebelum menyimpan.")
        return project

    def save_revision(project: dict, action: str, old_analysis: dict, old_offset: int) -> dict:
        refresh_position_warnings(project["analysis"])
        project["history"].append({
            "at": now(), "action": action, "revision": project["revision"],
            "analysis": old_analysis, "transposition": old_offset,
        })
        project["revision"] += 1
        return store.public(store.write(project))

    def refresh_position_warnings(analysis: dict):
        marker = "nada belum memiliki posisi senar/fret yang cocok."
        analysis["warnings"] = [w for w in analysis.get("warnings", []) if marker not in str(w)]
        count = sum(n.get("string") is None for n in analysis.get("notes", []))
        analysis["unassigned_notes"] = count
        if count:
            analysis["warnings"].append(f"{count} {marker} Nada tetap disimpan untuk diperiksa.")

    def progress(project_id: str, percent: int, message: str):
        with store.lock:
            project = store.read(project_id)
            project.update(status="processing", progress=min(99, max(0, int(percent))), message=message)
            store.write(project)

    def process(project_id: str):
        project = store.read(project_id)
        folder = store.folder(project_id)
        media_dir = folder / "media"
        media_dir.mkdir(exist_ok=True)
        try:
            progress(project_id, 3, "Menyiapkan bagian audio.")
            if project["source"]["kind"] == "youtube":
                source_path = download_youtube(project["source"]["url"], folder,
                                               project["source"]["start"], project["source"]["duration"])
                start = project["source"]["start"]
            else:
                source_path = folder / project["source"]["filename"]
                start = project["source"]["start"]
            clip = media_dir / "original.wav"
            prepare_clip(source_path, clip, start, project["source"]["duration"])
            if analyzer is None:
                from .audio_engine import analyze_audio
                worker = analyze_audio
            else:
                worker = analyzer
            analysis = worker(clip, folder, project["settings"], lambda p, m: progress(project_id, p, m))
            analysis["notes"] = assign_frets(analysis.get("notes", []),
                                              project["settings"]["tuning"], project["settings"]["capo"])
            analysis.setdefault("warnings", [])
            refresh_position_warnings(analysis)
            media = [{"name": "original", "label": "Audio asli", "path": str(clip),
                      "url": f"/api/projects/{project_id}/audio/original"}]
            labels = {"guitar": "Gitar", "bass": "Bass", "drums": "Drum", "piano": "Piano", "vocals": "Vokal", "other": "Instrumen lain"}
            for stem in analysis.pop("stems", []):
                name = stem["name"]
                if name not in labels:
                    continue
                destination = media_dir / (name + ".wav")
                if Path(stem["path"]).resolve() != destination.resolve():
                    shutil.copyfile(stem["path"], destination)
                media.append({"name": name, "label": labels[name], "path": str(destination),
                              "url": f"/api/projects/{project_id}/audio/{name}"})
            with store.lock:
                project = store.read(project_id)
                project.update(analysis=analysis, original_analysis=copy.deepcopy(analysis), media=media,
                               revision=1, status="ready", progress=100,
                               message="Analisis selesai. Dengarkan dan periksa bagian yang ditandai.")
                store.write(project)
        except Exception as error:
            LOG.exception("Analysis failed for project %s", project_id)
            with store.lock:
                project = store.read(project_id)
                message = str(error) if isinstance(error, (ValueError, RuntimeError)) else "Analisis gagal. Periksa pemasangan mesin audio dan coba bagian yang lebih pendek."
                project.update(status="error", message=message[:600])
                store.write(project)

    @app.get("/api/status")
    def status():
        return {"version": __version__, "capabilities": capabilities(),
                "authentication_required": bool(token),
                "limits": {"upload_mb": max_upload // 1024**2, "duration_seconds": max_duration},
                "techniques": "manual", "effects": "not_estimated"}

    @app.post("/api/session")
    async def login(request: Request):
        body = await request.json()
        if not isinstance(body, dict) or not isinstance(body.get("token"), str):
            raise HTTPException(422, "Kode akses tidak valid.")
        if token and not secrets.compare_digest(body["token"].encode(), token.encode()):
            raise HTTPException(401, "Kode akses tidak sesuai.")
        session = secrets.token_urlsafe(32)
        sessions[session] = time.time() + 86400
        response = JSONResponse({"ok": True})
        response.set_cookie("studio_session", session, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=86400)
        return response

    @app.get("/api/projects")
    def list_projects():
        return store.list()

    @app.get("/api/projects/{project_id}")
    def read_project(project_id: str):
        return store.public(get_project(project_id))

    @app.post("/api/projects", status_code=202)
    async def create_project(file: UploadFile | None = File(None), url: str = Form(""),
                             title: str = Form(""), start: float = Form(0), duration: float = Form(45),
                             tuning: str = Form("standard"), capo: int = Form(0), separate: bool = Form(True)):
        start = finite(start, "Waktu mulai", 0, 86400)
        duration = finite(duration, "Durasi", 1, max_duration)
        try:
            validate_settings(tuning, capo)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if bool(file and file.filename) == bool(url.strip()):
            raise HTTPException(422, "Pilih satu sumber: unggah file atau tautan YouTube.")
        settings = {"tuning": tuning, "capo": capo, "separate": separate, "engine": "basic_pitch"}
        if url.strip():
            try:
                canonical = youtube_url(url)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            source = {"kind": "youtube", "url": canonical, "start": start, "duration": duration}
            project = store.create(title.strip() or "Latihan dari YouTube", settings, source)
        else:
            suffix = Path(file.filename).suffix.lower()
            if suffix not in EXTENSIONS:
                raise HTTPException(422, "Format belum didukung. Gunakan WAV, MP3, M4A, FLAC, OGG, atau video yang memuat audio.")
            project = store.create(title.strip() or Path(file.filename).stem, settings,
                                   {"kind": "file", "filename": "upload" + suffix, "start": start, "duration": duration})
            try:
                size = 0
                with (store.folder(project["id"]) / ("upload" + suffix)).open("wb") as stream:
                    while chunk := await file.read(1024 * 1024):
                        size += len(chunk)
                        if size > max_upload:
                            raise HTTPException(413, f"Ukuran file melewati {max_upload // 1024**2} MB. Pilih file yang lebih kecil.")
                        stream.write(chunk)
                if not size:
                    raise HTTPException(422, "File audio kosong.")
            except BaseException:
                shutil.rmtree(store.folder(project["id"]), ignore_errors=True)
                raise
            finally:
                await file.close()
        jobs.submit(process, project["id"])
        return store.public(project)

    @app.post("/api/demo", status_code=202)
    def demo():
        project = store.create("Audio latihan sintetis", {"tuning": "standard", "capo": 0, "separate": False, "engine": "basic_pitch"},
                               {"kind": "synthetic", "filename": "demo.wav", "start": 0, "duration": 10})
        expected = create_demo(store.folder(project["id"]) / "demo.wav")
        (store.folder(project["id"]) / "expected.json").write_text(json.dumps(expected, indent=2))
        jobs.submit(process, project["id"])
        return store.public(project)

    @app.patch("/api/projects/{project_id}")
    def edit_project(project_id: str, payload: dict):
        with store.lock:
            project = editable(project_id, payload)
            original = copy.deepcopy(project["analysis"])
            analysis = copy.deepcopy(original)
            if "notes" in payload:
                notes = payload["notes"]
                if not isinstance(notes, list) or len(notes) > 20000:
                    raise HTTPException(422, "Daftar nada tidak valid.")
                seen = set()
                previous_notes = {n["id"]: n for n in original["notes"]}
                for note in notes:
                    if not isinstance(note, dict) or not isinstance(note.get("id"), str) or len(note["id"]) > 80 or note["id"] in seen:
                        raise HTTPException(422, "Setiap nada perlu ID yang unik.")
                    seen.add(note["id"])
                    note["start"] = finite(note.get("start"), "Mulai nada", 0, analysis["duration"])
                    note["end"] = finite(note.get("end"), "Akhir nada", 0, analysis["duration"] + 0.05)
                    if note["end"] <= note["start"]:
                        raise HTTPException(422, "Akhir nada harus setelah waktu mulainya.")
                    note["midi"] = integer(note.get("midi"), "Nada MIDI", 0, 127)
                    if note.get("confidence") is not None:
                        note["confidence"] = finite(note["confidence"], "Skor deteksi", 0, 1)
                    if "velocity" in note:
                        note["velocity"] = integer(note["velocity"], "Kekuatan nada", 1, 127)
                    if note.get("technique") not in TECHNIQUES:
                        raise HTTPException(422, "Teknik bermain belum dikenali oleh editor.")
                    options = positions_for_pitch(note["midi"], project["settings"]["tuning"], project["settings"]["capo"])
                    if note.get("string") is not None or note.get("fret") is not None:
                        position = {"string": integer(note.get("string"), "Senar", 1, 6),
                                    "fret": integer(note.get("fret"), "Fret", 0, 24)}
                        if position not in options:
                            raise HTTPException(422, "Nada tidak cocok dengan senar/fret, tuning, dan capo. Pilih posisi yang sesuai.")
                        note.update(position)
                    note["alternatives"] = options
                    before = previous_notes.get(note["id"], {})
                    changed = any(note.get(k) != before.get(k) for k in ("start", "end", "midi", "string", "fret", "technique"))
                    if changed:
                        note["edited"] = True
                        note["position_source"] = "user"
                        note["assignment_status"] = "edited"
                        if note.get("technique"):
                            note["technique_source"] = "user"
                # Preserve fixed editor positions and respect them when filling gaps.
                def overlaps(a, b):
                    return a["start"] < b["end"] - 1e-7 and b["start"] < a["end"] - 1e-7
                assigned = [note for note in notes if note.get("string") is not None]
                for index, note in enumerate(assigned):
                    if any(other["string"] == note["string"] and overlaps(note, other) for other in assigned[index + 1:]):
                        raise HTTPException(422, "Dua nada yang bertumpuk memakai senar yang sama. Ubah posisi atau durasi nadanya.")
                for note in sorted(notes, key=lambda n: (n["start"], -n["midi"])):
                    if note.get("string") is not None:
                        continue
                    held = [other for other in assigned if overlaps(note, other)]
                    occupied = {other["string"] for other in held}
                    for option in sorted(note["alternatives"], key=lambda p: p["fret"]):
                        frets = [other["fret"] for other in held if other["fret"] > 0]
                        if option["fret"] > 0:
                            frets.append(option["fret"])
                        if option["string"] not in occupied and (not frets or max(frets) - min(frets) <= 5):
                            note.update(option, position_source="optimizer", assignment_status="estimated", warnings=[])
                            assigned.append(note)
                            break
                    else:
                        note.update(string=None, fret=None, assignment_status="unassigned")
                analysis["notes"] = sorted(notes, key=lambda n: (n["start"], n["midi"]))
            if "chords" in payload:
                chords = payload["chords"]
                if not isinstance(chords, list) or len(chords) > 5000:
                    raise HTTPException(422, "Daftar chord tidak valid.")
                for chord in chords:
                    if not isinstance(chord, dict) or not isinstance(chord.get("label"), str) or len(chord["label"]) > 40:
                        raise HTTPException(422, "Nama chord tidak valid.")
                    try:
                        transpose_chord(chord["label"], 0)
                    except ValueError:
                        raise HTTPException(422, "Nama chord tidak dikenali. Gunakan misalnya C, Am, Fmaj7, atau G/B.") from None
                    chord["start"] = finite(chord.get("start"), "Mulai chord", 0, analysis["duration"])
                    chord["end"] = finite(chord.get("end"), "Akhir chord", 0, analysis["duration"] + 0.05)
                    if chord["end"] <= chord["start"]:
                        raise HTTPException(422, "Durasi chord tidak valid.")
                analysis["chords"] = chords
            if "bpm" in payload:
                analysis["bpm"] = finite(payload["bpm"], "Tempo", 20, 400) if payload["bpm"] is not None else None
                analysis["tempo_source"] = "user"
            if "key" in payload:
                key = payload["key"]
                if key is not None:
                    if not isinstance(key, dict) or key.get("root") not in ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B") or key.get("mode") not in ("major", "minor"):
                        raise HTTPException(422, "Nada dasar tidak valid.")
                    key = {"root": key["root"], "mode": key["mode"], "label": key["root"] + ("m" if key["mode"] == "minor" else ""), "source": "user"}
                analysis["key"] = key
            project["analysis"] = analysis
            return save_revision(project, "manual_edit", original, project["transposition"])

    @app.post("/api/projects/{project_id}/transpose")
    def transpose(project_id: str, payload: dict):
        offset = integer(payload.get("semitones"), "Transpose", -12, 12)
        with store.lock:
            project = editable(project_id, payload)
            old = copy.deepcopy(project["analysis"])
            old_offset = project["transposition"]
            delta = offset - old_offset
            if delta == 0:
                return store.public(project)
            try:
                project["analysis"]["notes"] = transpose_notes(old["notes"], delta,
                    project["settings"]["tuning"], project["settings"]["capo"])
                project["analysis"]["chords"] = [dict(chord, label=transpose_chord(chord["label"], delta)) for chord in old.get("chords", [])]
                if old.get("key"):
                    project["analysis"]["key"] = transpose_key(old["key"], delta)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
            project["transposition"] = offset
            return save_revision(project, "transpose", old, old_offset)

    @app.post("/api/projects/{project_id}/reset")
    def reset(project_id: str, payload: dict):
        with store.lock:
            project = editable(project_id, payload)
            old = copy.deepcopy(project["analysis"])
            old_offset = project["transposition"]
            project["analysis"] = copy.deepcopy(project["original_analysis"])
            project["transposition"] = 0
            return save_revision(project, "reset_to_original", old, old_offset)

    @app.post("/api/projects/{project_id}/undo")
    def undo(project_id: str, payload: dict):
        with store.lock:
            project = editable(project_id, payload)
            if not project["history"]:
                raise HTTPException(409, "Belum ada perubahan yang dapat dibatalkan.")
            previous = project["history"].pop()
            project["analysis"] = previous["analysis"]
            project["transposition"] = previous["transposition"]
            project["revision"] += 1
            return store.public(store.write(project))

    @app.get("/api/projects/{project_id}/audio/{name}")
    def audio(project_id: str, name: str, semitones: int = 0):
        project = get_project(project_id)
        media = next((item for item in project["media"] if item["name"] == name), None)
        if media is None:
            raise HTTPException(404, "Trek audio tidak ditemukan.")
        integer(semitones, "Transpose", -12, 12)
        path = Path(media["path"])
        if semitones:
            try:
                with audio_lock:
                    path = shifted_audio(path, store.folder(project_id) / "cache" / f"{name}_{semitones:+d}_hq1.wav", semitones)
            except SourceError as error:
                raise HTTPException(422, str(error)) from None
        return FileResponse(path, media_type="audio/wav", filename=f"{name}.wav")

    @app.get("/api/projects/{project_id}/export/{format}")
    def export(project_id: str, format: str):
        project = get_project(project_id)
        if project["status"] != "ready":
            raise HTTPException(409, "Analisis belum selesai.")
        if format == "json":
            output = store.public(project)
            output["original_analysis"] = project["original_analysis"]
            output["history"] = project["history"]
            body = json.dumps(output, ensure_ascii=False, indent=2)
            mime = "application/json"
        elif format == "txt":
            body = export_ascii(project["analysis"]["notes"], project["title"], project["analysis"].get("bpm"))
            mime = "text/plain; charset=utf-8"
        elif format == "mid":
            body = midi_bytes(project["analysis"])
            mime = "audio/midi"
        else:
            raise HTTPException(404, "Format ekspor belum tersedia.")
        return Response(body, media_type=mime,
                        headers={"Content-Disposition": f'attachment; filename="autotab-{project_id[:8]}.{format}"'})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
