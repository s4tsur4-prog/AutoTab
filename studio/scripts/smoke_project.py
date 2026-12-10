"""Exercise the real upload→models→tab→transpose→export workflow locally.

Uses original synthetic audio, not a commercial song or an accuracy benchmark.
Add --with-stems to exercise the real Demucs checkpoint as well.
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi.testclient import TestClient
from studio.app import create_app
from studio.demos import create_demo


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-stems", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / "synthetic.wav"
        create_demo(source)
        with TestClient(create_app(root / "projects", api_token="")) as client:
            with source.open("rb") as stream:
                response = client.post("/api/projects", files={"file": (source.name, stream, "audio/wav")},
                                       data={"title": "Synthetic pipeline check", "duration": "10", "separate": str(args.with_stems).lower()})
            response.raise_for_status()
            project_id = response.json()["id"]
            for attempt in range(300):
                project = client.get(f"/api/projects/{project_id}").json()
                if project["status"] in ("ready", "error"):
                    break
                time.sleep(1)
            if project["status"] != "ready":
                raise RuntimeError(project["message"])
            if args.with_stems:
                assert len(project["media"]) == 7, project["media"]
            assert project["analysis"]["notes"], "No notes detected in this synthetic integration fixture"
            for item in project["media"]:
                clip = client.get(item["url"])
                clip.raise_for_status()
                assert clip.content[:4] == b"RIFF"
            for format in ("txt", "mid", "json"):
                export = client.get(f"/api/projects/{project_id}/export/{format}")
                export.raise_for_status()
                assert len(export.content) > 20
            shifted = client.post(f"/api/projects/{project_id}/transpose", json={"revision": project["revision"], "semitones": 2})
            shifted.raise_for_status()
            assert shifted.json()["analysis"]["notes"][0]["midi"] == project["analysis"]["notes"][0]["midi"] + 2
            audio = client.get(f"/api/projects/{project_id}/audio/original?semitones=2")
            audio.raise_for_status()
            restored = client.post(f"/api/projects/{project_id}/reset", json={"revision": shifted.json()["revision"]})
            restored.raise_for_status()
            assert restored.json()["analysis"]["notes"] == project["analysis"]["notes"]
            print(json.dumps({"status": "passed", "fixture": "original synthetic plucks",
                              "actual_engines": project["analysis"]["engines"],
                              "media_tracks": len(project["media"]),
                              "detected_notes": len(project["analysis"]["notes"]),
                              "accuracy_claim": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
