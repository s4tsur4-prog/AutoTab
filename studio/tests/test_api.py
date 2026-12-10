"""API correctness checks with deterministic analysis, not model-accuracy tests.

Uploads still pass through the real FFmpeg preprocessing path. The model stub
isolates revision, correction, transpose, persistence, and input validation.
Real-model evaluation is performed separately with evaluate_audio.py.
"""

from __future__ import annotations

import copy
import io
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient
from studio.app import create_app


def wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * 24000)
    return buffer.getvalue()


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required for API upload checks")
class StudioApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="studio-api-test-")
        self.root = Path(self.temporary.name) / "projects"
        self.prepared_audio = []

        def deterministic_analyzer(path, directory, settings, progress):
            with wave.open(str(path), "rb") as handle:
                self.prepared_audio.append({"channels": handle.getnchannels(), "rate": handle.getframerate(),
                                            "duration": handle.getnframes() / handle.getframerate()})
            progress(80, "Memeriksa kontrak API.")
            return {
                "duration": 2.0, "bpm": 120.0, "beats": [0.0, 0.5, 1.0, 1.5],
                "key": {"root": "C", "mode": "major", "label": "C", "confidence": 0.7},
                "notes": [{"id": "n1", "start": 0.13, "end": 0.48, "midi": 60, "confidence": 0.8,
                           "velocity": 90, "technique": None, "pitch_bends": []},
                          {"id": "n2", "start": 1.07, "end": 1.49, "midi": 66, "confidence": 0.4,
                           "velocity": 80, "technique": None, "pitch_bends": []}],
                "chords": [{"id": f"c{i}", "start": i * 0.5, "end": (i + 1) * 0.5, "label": label, "confidence": 0.6}
                           for i, label in enumerate(["C", "Am", "F", "G"])],
                "warnings": [], "stems": [], "engines": {"notes": "test stub; not accuracy evidence"},
                "tone": {"status": "not_estimated"},
            }

        self.app = create_app(self.root, analyzer=deterministic_analyzer, api_token="")
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.temporary.cleanup()

    def upload(self, filename="phrase.wav"):
        response = self.client.post(
            "/api/projects", data={"start": "0.5", "duration": "2", "separate": "false"},
            files={"file": (filename, wav_bytes(), "audio/wav")},
        )
        self.assertEqual(response.status_code, 202, response.text)
        project_id = response.json()["id"]
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            project = self.client.get(f"/api/projects/{project_id}").json()
            if project["status"] in {"ready", "error"}:
                self.assertEqual(project["status"], "ready", project.get("message"))
                return project
            time.sleep(0.02)
        self.fail("Prepared audio did not finish within the API test timeout")

    def test_upload_uses_real_preprocessing_and_media_is_readable(self):
        project = self.upload()
        self.assertEqual(len(self.prepared_audio), 1)
        self.assertEqual(self.prepared_audio[0], {"channels": 2, "rate": 44100, "duration": 2.0})
        self.assertEqual(project["analysis"]["notes"][0]["start"], 0.13)
        self.assertEqual(project["analysis"]["notes"][1]["midi"], 66)
        self.assertNotIn("original_analysis", project)
        self.assertNotIn("path", project["media"][0])
        response = self.client.get(project["media"][0]["url"])
        self.assertEqual(response.status_code, 200)
        with wave.open(io.BytesIO(response.content), "rb") as handle:
            self.assertEqual(handle.getframerate(), 44100)

    def test_revision_conflict_prevents_lost_update(self):
        project = self.upload()
        path = f"/api/projects/{project['id']}"
        response = self.client.patch(path, json={"revision": project["revision"], "bpm": 123})
        self.assertEqual(response.status_code, 200, response.text)
        stale = self.client.patch(path, json={"revision": project["revision"], "bpm": 140})
        self.assertEqual(stale.status_code, 409)
        current = self.client.get(path).json()
        self.assertEqual(current["analysis"]["bpm"], 123)
        self.assertEqual(current["revision"], project["revision"] + 1)

    def test_transpose_and_reset_preserve_original_analysis(self):
        project = self.upload()
        path = f"/api/projects/{project['id']}"
        response = self.client.post(path + "/transpose", json={"revision": project["revision"], "semitones": 2})
        self.assertEqual(response.status_code, 200, response.text)
        transposed = response.json()
        self.assertEqual([c["label"] for c in transposed["analysis"]["chords"]], ["D", "Bm", "G", "A"])
        self.assertEqual([n["midi"] for n in transposed["analysis"]["notes"]], [62, 68])
        exported = self.client.get(path + "/export/json").json()
        self.assertEqual([n["midi"] for n in exported["original_analysis"]["notes"]], [60, 66])
        self.assertEqual(exported["original_analysis"]["notes"][0]["start"], 0.13)
        reset = self.client.post(path + "/reset", json={"revision": transposed["revision"]})
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(reset.json()["analysis"], project["analysis"])
        self.assertEqual(reset.json()["transposition"], 0)

    def test_mismatched_pitch_and_fret_is_rejected(self):
        project = self.upload()
        notes = copy.deepcopy(project["analysis"]["notes"])
        notes[0].update(midi=60, string=1, fret=0, edited=True)  # open E string is MIDI64, not60.
        response = self.client.patch(f"/api/projects/{project['id']}",
                                     json={"revision": project["revision"], "notes": notes})
        self.assertEqual(response.status_code, 422, response.text)
        current = self.client.get(f"/api/projects/{project['id']}").json()
        self.assertEqual(current["revision"], project["revision"])

    def test_invalid_urls_are_rejected_before_queueing(self):
        for url in ("https://127.0.0.1/admin", "file:///etc/passwd", "https://youtube.com.attacker.example/watch?v=lMiyjHbP60k",
                    "https://user:password@youtube.com/watch?v=lMiyjHbP60k", "https://youtube.com/playlist?list=anything"):
            with self.subTest(url=url):
                response = self.client.post("/api/projects", data={"url": url, "duration": "2"})
                self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_filename_cannot_select_filesystem_destination(self):
        project = self.upload("../../outside.wav")
        self.assertEqual(project["source"]["filename"], "upload.wav")
        self.assertTrue((self.root / project["id"] / "upload.wav").is_file())
        self.assertFalse((Path(self.temporary.name) / "outside.wav").exists())
        self.assertEqual(self.client.get("/api/projects/not-a-project").status_code, 404)
        self.assertEqual(self.client.get(f"/api/projects/{project['id']}/audio/project.json").status_code, 404)

    def test_access_token_protects_projects_and_audio(self):
        protected = create_app(Path(self.temporary.name) / "protected", api_token="test-access-only")
        with TestClient(protected) as client:
            self.assertEqual(client.get("/api/status").status_code, 200)
            self.assertEqual(client.get("/api/projects").status_code, 401)
            self.assertEqual(client.get("/api/projects/" + "a" * 32 + "/audio/original").status_code, 401)
            self.assertEqual(client.post("/api/session", json={"token": "wrong"}).status_code, 401)
            self.assertEqual(client.post("/api/session", json={"token": "test-access-only"}).status_code, 200)
            self.assertEqual(client.get("/api/projects").status_code, 200)
            self.assertEqual(client.post("/api/demo", headers={"Origin": "https://different.example"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
