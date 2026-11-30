"""Backup portátil e restauração local antes de abrir os repositórios de dados."""
import hashlib
import json
import math
import os
import stat
import struct
import tempfile
import threading
import zipfile
import zlib
from pathlib import Path
from uuid import uuid4

from .brain import STATUSES, atomic_write, normalize, now_iso
from .captures import CAPTURES_FILE
from .config import CORE_REQUEST_ID
from .conversations import ROBIN, USER, _valid_id, conversation_identity
from .resume_points import RESUME_FILE, _valid_snapshot

BACKUP_SUFFIX = ".robin-backup.zip"
BACKUP_DIR = ".robin-backups"
PREVIOUS_BACKUP = "antes-da-restauracao" + BACKUP_SUFFIX
_PENDING = "pendente.zip"
_APPLYING = "aplicando.zip"
_MANIFEST = "manifest.json"
_FORMAT = "robin-backup"
_VERSION = 1
_MAX_FILE = 32 * 1024 * 1024
_MAX_TOTAL = 128 * 1024 * 1024
_MAX_ENTRIES = 10000
_MAX_MANIFEST = 2 * 1024 * 1024
_ZIP_END = struct.Struct("<4sHHHHLLH")

_CORE, _BRAIN, _CONVERSATIONS = "memory.md", "brain.json", "conversas"
_GROUPS = {_CORE: "core", _BRAIN: "memory", CAPTURES_FILE: "captures",
           RESUME_FILE: "resume_points", _CONVERSATIONS: "conversations"}
FileMap = dict[str, bytes]


class BackupError(Exception):
    """Erro de validação ou de estado que pode ser exibido na interface."""


class RecoveryError(Exception):
    """O app deve aguardar a recuperação antes de acessar os dados."""


def _json(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=1) + "\n").encode("utf-8")


def _sha(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _inventory(files: FileMap) -> dict:
    return {name: _sha(data) for name, data in sorted(files.items())}


def _fingerprint(files: FileMap) -> str:
    return _sha(_json(_inventory(files)))


def _valid_name(name: str) -> bool:
    if name in _GROUPS and name != _CONVERSATIONS:
        return True
    directory, _, leaf = name.partition("/")
    stem, _, suffix = leaf.partition(".")
    return directory == _CONVERSATIONS and suffix in {"json", "chatgpt"} and _valid_id(stem)


def _checked(path: Path, *, directory: bool = False) -> bool:
    """Confere tipo e rejeita links e pontos de nova análise do Windows."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not directory and info.st_nlink > 1)
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise BackupError("Há um link ou um tipo de arquivo inesperado no caminho do backup.")
    return True


def _limit(files: FileMap) -> None:
    if (len(files) >= _MAX_ENTRIES or any(len(data) > _MAX_FILE for data in files.values())
            or sum(map(len, files.values())) > _MAX_TOTAL):
        raise BackupError("O backup excede o limite de 128 MB no total ou 32 MB por arquivo.")


def _local_paths(root: Path) -> dict[str, Path]:
    paths = {name: root / name for name in _GROUPS if name != _CONVERSATIONS}
    folder = root / _CONVERSATIONS
    if _checked(folder, directory=True):
        for path in folder.iterdir():
            name = f"{_CONVERSATIONS}/{path.name.lower()}"
            if _valid_name(name):
                if name in paths:
                    raise BackupError("Há dois arquivos para a mesma conversa na pasta de dados.")
                paths[name] = path
    return paths


def _local_files(root: Path) -> FileMap:
    files = {}
    total = 0
    for name, path in _local_paths(root).items():
        if not _checked(path):
            continue
        with path.open("rb") as handle:
            data = handle.read(min(_MAX_FILE, _MAX_TOTAL - total) + 1)
        total += len(data)
        files[name] = data
        if total > _MAX_TOTAL or len(data) > _MAX_FILE or len(files) >= _MAX_ENTRIES:
            _limit(files)
    return files


def _archive(path: Path, files: FileMap, *, base: str | None = None) -> None:
    _limit(files)
    manifest = {"format": _FORMAT, "version": _VERSION, "created_at": now_iso(), "sha256": _inventory(files)}
    if base is not None:
        manifest["base"] = base
    index = _json(manifest)
    if len(index) > _MAX_MANIFEST:
        raise BackupError("O índice do backup é grande demais.")
    fd, name = tempfile.mkstemp(prefix=".robin-backup-", suffix=".tmp", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "w+b") as handle:
            with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(_MANIFEST, index)
                for entry, data in files.items():
                    archive.writestr(entry, data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _unarchive(path: Path, *, internal: bool = False) -> tuple[FileMap, dict]:
    if not _checked(path):
        raise BackupError("O arquivo de backup não está disponível.")
    try:
        # Limita também o ZIP em disco e o tamanho da lista de arquivos.
        if path.stat().st_size > _MAX_TOTAL + _MAX_FILE:
            raise BackupError("O arquivo de backup é grande demais.")
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            if size < _ZIP_END.size:
                raise BackupError("O arquivo escolhido não é um ZIP do Robin.")
            handle.seek(-_ZIP_END.size, os.SEEK_END)
            signature, disk, index_disk, disk_count, count, index_size, offset, comment = _ZIP_END.unpack(
                handle.read(_ZIP_END.size),
            )
            # O Robin escreve um ZIP simples, sem comentários, e limita o catálogo antes de o carregar.
            if (signature != b"PK\x05\x06" or disk or index_disk or comment or disk_count != count
                    or count > _MAX_ENTRIES or index_size > _MAX_ENTRIES * 128
                    or offset + index_size + _ZIP_END.size != size):
                raise BackupError("O índice do ZIP é inválido ou grande demais.")
            files, manifest = _read_zip(handle, internal=internal)
    except (ValueError, OSError, RecursionError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error,
            struct.error) as error:
        raise BackupError("Não foi possível ler o ZIP do Robin. Confira se o arquivo está íntegro.") from error
    _limit(files)
    if manifest.get("sha256") != _inventory(files):
        raise BackupError("O conteúdo do backup diverge do índice de integridade.")
    return files, manifest


def _read_zip(handle, *, internal: bool) -> tuple[FileMap, dict]:
    with zipfile.ZipFile(handle) as archive:
        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (not 1 <= len(entries) <= _MAX_ENTRIES or len(names) != len(entries)
                or _MANIFEST not in names or any(not _valid_name(name) for name in names - {_MANIFEST})
                or any(entry.file_size > _MAX_FILE or entry.is_dir() or entry.flag_bits & 1
                       or entry.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
                       or stat.S_ISLNK(entry.external_attr >> 16) for entry in entries)
                or sum(entry.file_size for entry in entries) > _MAX_TOTAL + _MAX_MANIFEST):
            raise BackupError("O ZIP contém arquivos inesperados ou excede os limites do backup.")
        if archive.getinfo(_MANIFEST).file_size > _MAX_MANIFEST:
            raise BackupError("O índice do backup é grande demais.")
        manifest = json.loads(archive.read(_MANIFEST))
        if (not isinstance(manifest, dict) or manifest.get("format") != _FORMAT
                or type(manifest.get("version")) is not int or manifest["version"] != _VERSION):
            raise BackupError("Formato ou versão de backup incompatível.")
        if internal and not isinstance(manifest.get("base"), str) or not internal and "base" in manifest:
            raise BackupError("O arquivo escolhido não é um backup portátil do Robin.")
        files = {entry.filename: archive.read(entry) for entry in entries if entry.filename != _MANIFEST}
    return files, manifest


def _strings(record, fields) -> bool:
    return isinstance(record, dict) and all(isinstance(record.get(field), str) for field in fields)


def _records(value, valid) -> bool:
    return (isinstance(value, list) and all(valid(record) and _valid_id(record.get("id")) for record in value)
            and len({record["id"] for record in value}) == len(value))


def _memory_item(item) -> bool:
    if (not _strings(item, ("content", "created_at", "updated_at"))
            or item.get("status") not in STATUSES or "status" not in item
            or not isinstance(item.get("tags"), list) or not all(isinstance(tag, str) for tag in item["tags"])
            or type(item.get("pinned", False)) is not bool
            or any(item.get(key) is not None and not isinstance(item[key], str)
                   for key in ("done_at", "updated_by", "request_id"))):
        return False
    embedding = item.get("embedding")
    return embedding is None or (isinstance(embedding, list) and len(embedding) <= 4096
                                 and all(type(number) in (int, float) and math.isfinite(number) for number in embedding))


def _capture(item) -> bool:
    return (_strings(item, ("text", "created_at"))
            and (item.get("resolved_at") is None or isinstance(item["resolved_at"], str)))


def _resume(item) -> bool:
    return (_strings(item, ("project", "summary", "updated_at")) and bool(normalize(item["project"]))
            and type(item.get("revision")) is int
            and ("snapshot" not in item or _valid_snapshot(item["snapshot"])))


def _message(item) -> bool:
    if (not _strings(item, ("role", "text", "created_at")) or item["role"] not in (USER, ROBIN)
            or item.get("status") not in (None, "stopped", "error")
            or item.get("error") is not None and not isinstance(item["error"], dict)):
        return False
    actions = item.get("actions")
    if isinstance(actions, dict):
        return (item["role"] == USER and isinstance(actions.get("profile", ""), str)
                and ("attachments" not in actions or (isinstance(actions["attachments"], list)
                     and all(isinstance(name, str) for name in actions["attachments"]))))
    return actions is None or (isinstance(actions, list) and all(isinstance(action, dict) for action in actions))


def _decode(files: FileMap) -> dict:
    decoded = {}
    conversations = {}
    for name, content in files.items():
        try:
            text = content.decode("utf-8")
            data = text if name == _CORE else json.loads(text)
            if name == _CORE:
                valid = "\x00" not in text
            elif name == _BRAIN:
                valid = isinstance(data, dict) and data.get("version") == 1 and _records(data.get("items"), _memory_item)
                if valid:
                    # Versões anteriores já suportam itens sem vetor.
                    for item in data["items"]:
                        item.setdefault("embedding", None)
            elif name == CAPTURES_FILE:
                valid = _records(data, _capture)
            elif name == RESUME_FILE:
                valid = (isinstance(data, dict) and _records(list(data.values()), _resume)
                         and all(key == item["id"] for key, item in data.items())
                         and len({normalize(item["project"]) for item in data.values()}) == len(data))
            else:
                stem = Path(name).stem
                valid = (_strings(data, ("title", "created_at", "updated_at")) and data.get("id") == stem
                         and _records(data.get("messages"), _message) and stem not in conversations
                         and (conversation_identity(data)[0] == "chatgpt") == name.endswith(".chatgpt"))
                if valid:
                    conversations[stem] = (name, data, content)
            if not valid:
                raise ValueError
        except (TypeError, ValueError, OverflowError, RecursionError) as error:
            raise BackupError(f"Os dados de {_GROUPS.get(name, 'conversas')} não estão no formato do Robin.") from error
        decoded[name] = data
    decoded[_CONVERSATIONS] = conversations
    return decoded


def _changes(local_files: FileMap, incoming_files: FileMap, seed: str, replace: set[str]) -> tuple[FileMap, dict]:
    local, incoming = _decode(local_files), _decode(incoming_files)
    summary = {key: dict(new=0, same=0, conflicts=0, protected=0, examples=[]) for key in _GROUPS.values()}
    writes = {}

    def take(group: str, old, new, *, protected: bool = False) -> bool:
        stats = summary[group]
        if old is None:
            stats["new"] += 1
            return True
        if old == new:
            stats["same"] += 1
            return False
        if protected:
            stats["protected"] += 1
            return False
        stats["conflicts"] += 1
        if len(stats["examples"]) < 3:
            field = {"memory": "content", "captures": "text", "resume_points": "summary",
                     "conversations": "title"}.get(group)
            snippets = (old[field], new[field]) if field else (old, new)
            stats["examples"].append([snip[:240] + ("…" if len(snip) > 240 else "") for snip in snippets])
        return group in replace

    if _CORE in incoming:
        current = local.get(_CORE)
        normalized = lambda text: text.replace("\r\n", "\n") if text is not None else None
        value = normalized(current)
        if value == normalized(seed) and value != normalized(incoming[_CORE]):
            value = None
        if take("core", value, normalized(incoming[_CORE])):
            writes[_CORE] = incoming_files[_CORE]

    for name in (_BRAIN, CAPTURES_FILE, RESUME_FILE):
        if name not in incoming:
            continue
        if name == _BRAIN:
            existing = {item["id"]: item for item in local.get(name, {}).get("items", [])}
            items = (item for item in incoming[name]["items"] if not item.get("pinned"))
        elif name == CAPTURES_FILE:
            existing = {item["id"]: item for item in local.get(name, [])}
            items = iter(incoming[name])
        else:
            existing = dict(local.get(name, {}))
            items = iter(incoming[name].values())
        projects = {normalize(item["project"]): key for key, item in existing.items()} if name == RESUME_FILE else {}
        changed = False
        for item in items:
            key = item["id"]
            conflict = False
            if name == RESUME_FILE:
                project = normalize(item["project"])
                same_project = projects.get(project)
                conflict = (same_project is not None and same_project != key
                            and (key in existing or same_project in incoming[name]))
                if not conflict and same_project is not None:
                    key = same_project
                    item = {**item, "id": key}
            current = existing.get(key)
            protected = conflict or (name == _BRAIN and bool(current and current.get("pinned")))
            if take(_GROUPS[name], existing[same_project] if conflict else current, item, protected=protected):
                existing[key] = item
                changed = True
        if changed:
            if name == _BRAIN:
                value = {"version": 1, "items": list(existing.values())}
            elif name == CAPTURES_FILE:
                value = sorted(existing.values(), key=lambda item: item["created_at"], reverse=True)
            else:
                value = existing
            writes[name] = _json(value)

    for key, (name, item, contents) in incoming[_CONVERSATIONS].items():
        current = local[_CONVERSATIONS].get(key)
        protected = bool(current and (current[0] != name or conversation_identity(current[1]) != conversation_identity(item)))
        if take("conversations", current[1] if current else None, item, protected=protected):
            writes[name] = contents
    return writes, summary


class Backups:
    def __init__(self, root: Path, seed: Path, result: dict | None = None):
        self.root = root
        self.folder = root / BACKUP_DIR
        self._seed = seed
        self._result = result
        self._lock = threading.Lock()
        self._preview: tuple[str, str, FileMap] | None = None

    def _folder_exists(self) -> bool:
        return _checked(self.folder, directory=True)

    def _pending(self) -> bool:
        return self._folder_exists() and _checked(self.folder / _PENDING)

    def status(self) -> dict:
        with self._lock:
            previous = self.folder / PREVIOUS_BACKUP
            return {"pending": self._pending(), "result": self._result,
                    "previous": str(previous) if self._folder_exists() and _checked(previous) else ""}

    def export(self, target: Path, *, cloud_core: bool = False) -> None:
        with self._lock:
            if not target.name.casefold().endswith(BACKUP_SUFFIX):
                raise BackupError(f"Use um nome terminado em {BACKUP_SUFFIX}.")
            _checked(target)
            target = target.resolve()
            if target.is_relative_to(self.root):
                raise BackupError("Escolha um local fora da pasta de dados do Robin para exportar.")
            _checked(target)
            files = _local_files(self.root)
            data = _decode(files)
            items = data.get(_BRAIN, {}).get("items", [])
            pinned = [item for item in items if item.get("pinned")]
            if cloud_core and pinned:
                pinned.sort(key=lambda item: (item.get("request_id") != CORE_REQUEST_ID, item["created_at"]))
                files[_CORE] = "\n\n".join(item["content"] for item in pinned).encode("utf-8")
            if pinned:
                files[_BRAIN] = _json({"version": 1, "items": [item for item in items if not item.get("pinned")]})
            if not files:
                raise BackupError("Ainda não há dados para exportar.")
            _archive(target, files)

    def preview(self, path: Path) -> dict:
        with self._lock:
            self._preview = None
            if self._pending():
                raise BackupError("Cancele a restauração agendada antes de escolher outro backup.")
            incoming, manifest = _unarchive(path)
            current = _local_files(self.root)
            _, summary = _changes(current, incoming, self._read_seed(), set())
            token = uuid4().hex
            self._preview = (token, _fingerprint(current), incoming)
            return {"token": token, "summary": summary, "name": path.name,
                    "created_at": manifest.get("created_at") if isinstance(manifest.get("created_at"), str) else ""}

    def stage(self, token: str, replace: list[str]) -> None:
        with self._lock:
            if not self._preview or self._preview[0] != token or self._pending():
                raise BackupError("Abra a prévia do backup novamente.")
            if any(not isinstance(group, str) or group not in _GROUPS.values() for group in replace):
                raise BackupError("Escolha de restauração inválida.")
            _, base, incoming = self._preview
            current = _local_files(self.root)
            if _fingerprint(current) != base:
                self._preview = None
                raise BackupError("Os dados mudaram desde a prévia. Escolha o backup de novo.")
            writes, _ = _changes(current, incoming, self._read_seed(), set(replace))
            if not writes:
                raise BackupError("Nenhuma mudança para restaurar com essas escolhas.")
            _limit(current | writes)
            if not self._folder_exists():
                self.folder.mkdir()
            _archive(self.folder / _PENDING, writes, base=base)
            self._preview = None
            self._result = None

    def cancel(self) -> None:
        with self._lock:
            if self._pending():
                (self.folder / _PENDING).unlink()
            self._preview = None
            self._result = None

    def _read_seed(self) -> str:
        return self._seed.read_text(encoding="utf-8") if self._seed.is_file() else ""


def _target(root: Path, name: str, paths: dict[str, Path]) -> Path:
    target = paths.get(name, root / name)
    if target.parent != root:
        _checked(target.parent, directory=True)
    return target


def _rollback(root: Path, applying: Path, previous: Path, writes: FileMap) -> None:
    before, _ = _unarchive(previous)
    paths = _local_paths(root)
    for name, new in writes.items():
        target = _target(root, name, paths)
        exists = _checked(target)
        current = None
        if exists:
            with target.open("rb") as handle:
                current = handle.read(_MAX_FILE + 1)
        original = before.get(name)
        if current == original:
            continue
        if current != new:
            raise RecoveryError("Um arquivo do Robin mudou durante a recuperação.")
        if original is None:
            target.unlink()
        else:
            atomic_write(target, original.decode("utf-8"), ".robin-backup-")
    applying.unlink()


def apply_pending(root: Path, *, cloud_connected: bool) -> dict | None:
    """Chamado com a instância única adquirida, antes de carregar dados ou conectar a nuvem."""
    folder = root / BACKUP_DIR
    if not _checked(folder, directory=True):
        return None
    pending, applying, previous = folder / _PENDING, folder / _APPLYING, folder / PREVIOUS_BACKUP
    if _checked(applying):
        try:
            writes, _ = _unarchive(applying, internal=True)
            _rollback(root, applying, previous, writes)
        except (BackupError, OSError, ValueError) as error:
            raise RecoveryError("A recuperação precisa de acesso à pasta de dados do Robin.") from error
        return {"state": "failed", "message": "Uma restauração interrompida foi desfeita. Os dados anteriores foram mantidos."}
    if not _checked(pending):
        return None
    try:
        writes, manifest = _unarchive(pending, internal=True)
        if cloud_connected:
            raise BackupError("O Supabase está conectado. Desconecte-o e prepare a restauração de novo.")
        current = _local_files(root)
        if _fingerprint(current) != manifest["base"]:
            raise BackupError("Os dados mudaram depois da confirmação. Cancele o agendamento e confira o backup de novo.")
        _decode(current | writes)
        paths = _local_paths(root)
        _checked(previous)
        _archive(previous, current)
        os.replace(pending, applying)
    except (BackupError, OSError) as error:
        return {"state": "failed", "message": str(error) if isinstance(error, BackupError)
                else "Não foi possível preparar a restauração. Os dados anteriores foram mantidos."}
    try:
        for name, data in writes.items():
            target = _target(root, name, paths)
            _checked(target)
            atomic_write(target, data.decode("utf-8"), ".robin-backup-")
        applying.unlink()
    except (BackupError, OSError, ValueError) as error:
        try:
            _rollback(root, applying, previous, writes)
        except (BackupError, OSError, ValueError) as recovery:
            raise RecoveryError("A recuperação precisa de acesso à pasta de dados do Robin.") from recovery
        return {"state": "failed", "message": "A gravação falhou e o Robin restaurou os dados anteriores."}
    return {"state": "restored", "message": "Backup restaurado. Uma cópia dos dados anteriores foi guardada."}
