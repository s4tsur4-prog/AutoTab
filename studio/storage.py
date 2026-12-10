"""Small, atomic project store. Run one API worker per data directory."""
from __future__ import annotations

import copy
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProjectStore:
    def __init__(self, root: Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()

    def folder(self, project_id: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{32}", project_id):
            raise KeyError("Proyek tidak ditemukan.")
        return self.root / project_id

    def read(self, project_id: str) -> dict:
        with self.lock:
            try:
                return json.loads((self.folder(project_id) / "project.json").read_text())
            except (FileNotFoundError, json.JSONDecodeError):
                raise KeyError("Proyek tidak ditemukan.") from None

    def write(self, project: dict) -> dict:
        with self.lock:
            folder = self.folder(project["id"])
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            project["updated_at"] = now()
            target = folder / "project.json"
            temporary = folder / (".project-" + uuid.uuid4().hex + ".tmp")
            temporary.write_text(json.dumps(project, ensure_ascii=False, allow_nan=False, indent=2))
            temporary.chmod(0o600)
            temporary.replace(target)
            return copy.deepcopy(project)

    def create(self, title: str, settings: dict, source: dict) -> dict:
        return self.write({
            "id": uuid.uuid4().hex, "title": title[:160], "created_at": now(),
            "status": "queued", "progress": 0, "message": "Menunggu giliran analisis.",
            "settings": settings, "source": source, "revision": 0,
            "transposition": 0, "analysis": None, "original_analysis": None,
            "history": [], "media": [],
        })

    def list(self) -> list[dict]:
        result = []
        with self.lock:
            for item in self.root.glob("*/project.json"):
                try:
                    project = json.loads(item.read_text())
                    result.append({k: project.get(k) for k in (
                        "id", "title", "status", "progress", "message", "updated_at", "revision"
                    )})
                except (OSError, json.JSONDecodeError):
                    continue
        return sorted(result, key=lambda x: x.get("updated_at", ""), reverse=True)

    def recover_interrupted(self) -> None:
        for item in self.list():
            if item["status"] in ("queued", "processing"):
                project = self.read(item["id"])
                project.update(status="error", message="Analisis terhenti saat aplikasi dimulai ulang. Buat analisis baru dari sumber yang sama.")
                self.write(project)

    @staticmethod
    def public(project: dict) -> dict:
        output = copy.deepcopy(project)
        output.pop("original_analysis", None)
        output["history_count"] = len(output.pop("history", []))
        for media in output.get("media", []):
            media.pop("path", None)
        return output
