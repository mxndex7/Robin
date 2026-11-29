"""Capturas pessoais, gravadas no PC sem consultar o provedor de chat."""

import json
from pathlib import Path
import threading
from uuid import uuid4

from .brain import atomic_write, now_iso

CAPTURES_FILE = "capturas.json"
CAPTURE_LIMIT = 2000


class CaptureStore:
    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()

    def _load(self) -> list[dict]:
        try:
            items = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except ValueError:
            raise OSError("Arquivo de capturas inválido.") from None
        if not isinstance(items, list) or not all(
            isinstance(item, dict)
            and all(isinstance(item.get(key), str) for key in ("id", "text", "created_at"))
            and (item.get("resolved_at") is None or isinstance(item["resolved_at"], str))
            for item in items
        ):
            raise OSError("Arquivo de capturas inválido.")
        return items

    def _write(self, items: list[dict]) -> None:
        atomic_write(self._path, json.dumps(items, indent=2) + "\n", ".capturas-")

    def add(self, text: str) -> dict:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Escreva uma anotação para salvar.")
        text = text.strip()
        if len(text) > CAPTURE_LIMIT:
            raise ValueError(f"Use até {CAPTURE_LIMIT} caracteres por captura.")
        item = {"id": str(uuid4()), "text": text, "created_at": now_iso(), "resolved_at": None}
        with self._lock:
            self._write([item, *self._load()])
        return item

    def list(self, resolved: bool) -> list[dict]:
        with self._lock:
            return [item for item in self._load() if bool(item.get("resolved_at")) is resolved]

    def set_resolved(self, item_id: str, resolved: bool) -> None:
        with self._lock:
            items = self._load()
            item = next((item for item in items if item["id"] == item_id), None)
            if item is None:
                raise LookupError
            if bool(item.get("resolved_at")) is not resolved:
                item["resolved_at"] = now_iso() if resolved else None
                self._write(items)
