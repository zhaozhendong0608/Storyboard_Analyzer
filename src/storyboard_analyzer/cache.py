from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


CHUNK_BYTES = 1024 * 1024  # 1 MB head + 1 MB tail for fast hashing


def compute_file_hash(file_path: Path) -> str:
    """Compute a fast, deterministic content hash from head/tail bytes and file size."""
    stat = file_path.stat()
    hasher = hashlib.sha256()
    hasher.update(str(stat.st_size).encode("utf-8"))
    with file_path.open("rb") as f:
        head = f.read(CHUNK_BYTES)
        hasher.update(head)
        if stat.st_size > CHUNK_BYTES:
            f.seek(max(0, stat.st_size - CHUNK_BYTES))
            hasher.update(f.read(CHUNK_BYTES))
    return hasher.hexdigest()[:16]


def compute_url_hash(url: str, max_height: int) -> str:
    """Compute a deterministic hash for an online video URL + target resolution."""
    normalized = f"{url.strip()}|h={max_height}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


class TaskCache:
    """Manages content-hashed intermediate artifacts inside temp_workspace."""

    def __init__(self, temp_root: Path, content_hash: str) -> None:
        self.root = temp_root / content_hash
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        self.grids_dir = self.root / "grids"
        self.shots_dir = self.root / "shots"
        self.scenes_path = self.root / "scenes.json"
        self.transcript_path = self.root / "transcript.json"
        self.audio_path = self.root / "audio.mp3"
        self._manifest: dict[str, Any] = self._load_manifest()

    def _load_manifest(self) -> dict[str, Any]:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_manifest(self) -> None:
        self.manifest_path.write_text(
            json.dumps(self._manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def is_done(self, stage: str) -> bool:
        val = self._manifest.get(stage)
        return val is not None and val is not False

    def mark_done(self, stage: str, meta: Any = True) -> None:
        self._manifest[stage] = meta
        self._save_manifest()

    def get(self, key: str, default: Any = None) -> Any:
        return self._manifest.get(key, default)

    def reset(self) -> None:
        self._manifest = {}
        self._save_manifest()
