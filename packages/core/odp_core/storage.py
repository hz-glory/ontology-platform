"""Object storage adapter for uploaded import files.

The platform contract stores import files in S3/MinIO. Local development and
the current Docker stack have no S3 client in the Python image yet, so the
runtime uses a small filesystem adapter behind the same interface. Swapping in
an S3 adapter later does not change the import service or API.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Protocol

from odp_core.settings import get_settings


class ObjectStorage(Protocol):
    def put(self, key: str, content: bytes) -> None: ...

    def get(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


class LocalObjectStorage:
    """Store objects as files beneath a configured root directory."""

    def __init__(self, root: str | Path | None = None) -> None:
        self.root = Path(root or get_settings().import_storage_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, key: str, content: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)

    def _path(self, key: str) -> Path:
        if not key or Path(key).is_absolute():
            raise ValueError("storage key must be a relative path")
        candidate = (self.root / key).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ValueError("storage key escapes the storage root")
        return candidate


def get_object_storage() -> ObjectStorage:
    return LocalObjectStorage()
