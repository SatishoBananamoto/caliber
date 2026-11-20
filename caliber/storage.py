"""Persistence for caliber predictions.

v0.1: flat JSON files. One file per agent.
"""

from __future__ import annotations

import json
import os
import tempfile
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

if TYPE_CHECKING:
    from caliber.tracker import Prediction


def _require_agent_name(agent_name: str) -> str:
    if not isinstance(agent_name, str) or not agent_name or agent_name.strip() == "":
        raise ValueError("agent_name must be a non-empty string")
    if "\x00" in agent_name:
        raise ValueError("agent_name must not contain a null byte")
    return agent_name


class Storage(ABC):
    """Abstract storage backend."""

    @abstractmethod
    def save(self, agent_name: str, predictions: list[Prediction]) -> None: ...

    @abstractmethod
    def load(self, agent_name: str) -> list[Prediction]: ...


class FileStorage(Storage):
    """Store predictions as JSON files, one per agent."""

    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _contained(self, path: Path) -> Path:
        """Resolve *path* and reject anything outside the store directory."""
        store = self.directory.resolve()
        resolved = path.resolve()
        try:
            resolved.relative_to(store)
        except ValueError as exc:
            raise ValueError("agent_name would escape the storage directory") from exc
        return resolved

    def _path_for(self, agent_name: str) -> Path:
        safe_name = quote(_require_agent_name(agent_name), safe="")
        return self._contained(self.directory / f"{safe_name}.json")

    def _legacy_path_for(self, agent_name: str) -> Path:
        safe_name = agent_name.replace("/", "_").replace("\\", "_").replace(" ", "_")
        return self._contained(self.directory / f"{safe_name}.json")

    def save(self, agent_name: str, predictions: list[Prediction]) -> None:
        path = self._path_for(agent_name)
        data = {
            "agent_name": agent_name,
            "predictions": [p.to_dict() for p in predictions],
        }
        payload = json.dumps(data, indent=2) + "\n"
        fd, tmp_name = tempfile.mkstemp(
            dir=str(path.parent), prefix=".caliber-", suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except FileNotFoundError:
                pass
            raise

    def load(self, agent_name: str) -> list[Prediction]:
        from caliber.tracker import Prediction

        path = self._path_for(agent_name)
        if not path.exists():
            try:
                legacy_path = self._legacy_path_for(agent_name)
            except ValueError:
                return []
            if legacy_path.exists():
                path = legacy_path
        if not path.exists():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        return [Prediction.from_dict(p) for p in data["predictions"]]


class MemoryStorage(Storage):
    """In-memory storage for testing."""

    def __init__(self):
        self._store: dict[str, list[dict]] = {}

    def save(self, agent_name: str, predictions: list[Prediction]) -> None:
        self._store[agent_name] = [p.to_dict() for p in predictions]

    def load(self, agent_name: str) -> list[Prediction]:
        from caliber.tracker import Prediction

        if agent_name not in self._store:
            return []
        return [Prediction.from_dict(p) for p in self._store[agent_name]]
