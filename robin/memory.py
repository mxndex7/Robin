"""memory.md: leitura, gravação e sincronização Git opcional (quando a pasta de dados é um repositório)."""

import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .config import DATA_DIR, MEMORY_FILE, MEMORY_SEED

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def read_memory() -> str:
    """Conteúdo do memory.md. Se ele não existir, nasce da semente memory.example.md (empacotada
    no exe). Quebras de linha em \\n."""
    if not MEMORY_FILE.exists():
        content = MEMORY_SEED.read_text(encoding="utf-8") if MEMORY_SEED.exists() else ""
        MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        MEMORY_FILE.write_text(content, encoding="utf-8", newline="\n")
    return MEMORY_FILE.read_text(encoding="utf-8")


def memory_is_blank() -> bool:
    """True se o memory.md não existe ou só tem espaços."""
    return not MEMORY_FILE.exists() or not MEMORY_FILE.read_text(encoding="utf-8").strip()


def write_memory(content: str) -> None:
    """Grava o memory.md mantendo o estilo de quebra de linha que o arquivo já usa."""
    newline = "\n"
    if MEMORY_FILE.exists() and b"\r\n" in MEMORY_FILE.read_bytes():
        newline = "\r\n"
    MEMORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MEMORY_FILE.write_text(content.replace("\r\n", "\n"), encoding="utf-8", newline=newline)


def _git(*args: str, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(DATA_DIR),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
        timeout=timeout,
    )


def git_available() -> bool:
    """True se a própria pasta de dados é a raiz de um repositório Git (e o git está instalado).
    Uma pasta dentro de outro repositório não conta: o sync faria commit da memória nele."""
    if not DATA_DIR.is_dir():
        return False
    try:
        result = _git("rev-parse", "--show-toplevel", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0 and Path(result.stdout.strip()).resolve() == DATA_DIR.resolve()


SYNC_MESSAGE = "Auto-sync: atualização da memória do Robin"
_MEMORY_NAME = "memory.md"
# Credenciais embutidas em URLs de remoto (https://usuario:token@host) nunca vão para log ou interface.
_URL_CREDENTIALS = re.compile(r"(\w+://)[^/\s@]+@")
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class _SyncStop(Exception):
    """O sync parou num estado seguro (nada foi publicado além do permitido)."""


def _redact(text: str) -> str:
    return _URL_CREDENTIALS.sub(r"\1***@", text.strip())


def _checked(*args: str, timeout: int, action: str) -> str:
    result = _git(*args, timeout=timeout)
    if result.returncode != 0:
        raise _SyncStop(f"{action} falhou: {_redact(result.stderr)}")
    return result.stdout.strip()


def _memory_changed() -> bool:
    """memory.md (já no índice) difere do HEAD? Repositório sem commits: sim."""
    if _git("rev-parse", "--verify", "--quiet", "HEAD", timeout=5).returncode != 0:
        return True
    diff = _git("diff", "--cached", "--quiet", "HEAD", "--", _MEMORY_NAME, timeout=15)
    if diff.returncode not in (0, 1):
        raise _SyncStop(f"git diff falhou: {_redact(diff.stderr)}")
    return diff.returncode == 1


def _commit_shape(sha: str) -> tuple[list[str], str, list[str]]:
    """(pais, assunto, arquivos alterados) de um commit."""
    parents, _, subject = _checked("log", "-1", "--format=%P%x00%s", sha, timeout=10,
                                   action="git log").partition("\x00")
    files = _checked("diff-tree", "--root", "--no-commit-id", "--name-only", "-r", sha, timeout=10,
                     action="git diff-tree").splitlines()
    return parents.split(), subject, files


def _is_robin_commit(sha: str) -> bool:
    """Formato do commit do sync: um único pai, a mensagem do Robin e só o memory.md alterado. Não prova
    a procedência (qualquer um pode imitar o formato): isso vem do registro local (_recorded)."""
    parents, subject, files = _commit_shape(sha)
    return len(parents) == 1 and subject == SYNC_MESSAGE and files == [_MEMORY_NAME]


# ---------- registro de procedência ----------
# Os SHAs dos commits que o próprio sync criou ficam em .git/robin-sync.json: fora da árvore de trabalho
# (nunca entram num commit) e por repositório. Só eles podem ser enviados automaticamente. Commits de
# versões anteriores do Robin não têm registro e são tratados como do usuário (o envio fica suspenso).
_RECORD = "robin-sync.json"
_RECORD_LIMIT = 500


def _record_path() -> Path:
    path = Path(_checked("rev-parse", "--git-path", _RECORD, timeout=5, action="git rev-parse"))
    return path if path.is_absolute() else DATA_DIR / path


def _read_record(path: Path) -> list[str]:
    """SHAs registrados, em ordem. Registro ausente ou ilegível: nenhum (conservador)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    commits = data.get("commits", []) if isinstance(data, dict) else []
    return [sha for sha in commits if isinstance(sha, str) and _SHA.fullmatch(sha)]


def _recorded() -> set[str]:
    return set(_read_record(_record_path()))


def _remember(sha: str) -> None:
    """Acrescenta o SHA ao registro (gravação atômica). Falha: o commit fica local e nada é enviado."""
    path = _record_path()
    commits = [item for item in _read_record(path) if item != sha] + [sha]
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix=".robin-sync-", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"commits": commits[-_RECORD_LIMIT:]}, handle)
        os.replace(temp, path)
    except OSError as error:
        if temp:
            try:
                os.unlink(temp)
            except OSError:
                pass
        raise _SyncStop("A memória foi salva no commit local, mas o registro do sync não pôde ser gravado; "
                        "o envio automático foi suspenso.") from error


# ---------- commit ----------

def _commit_memory() -> None:
    """Commit só do memory.md (commit --only: o índice do usuário fica fora) e registro do SHA criado,
    depois de conferir que é exatamente o commit esperado: pai = HEAD de antes, só o memory.md, com o
    conteúdo que o Robin pôs no índice e a mensagem do sync."""
    before = _git("rev-parse", "--verify", "--quiet", "HEAD^{commit}", timeout=5).stdout.strip()
    _checked("add", "--", _MEMORY_NAME, timeout=15, action="git add")
    if not _memory_changed():
        return
    blob = _checked("rev-parse", f":{_MEMORY_NAME}", timeout=5, action="git rev-parse")
    _checked("commit", "--only", "-m", SYNC_MESSAGE, "--", _MEMORY_NAME, timeout=15, action="git commit")
    sha = _checked("rev-parse", "--verify", "HEAD^{commit}", timeout=5, action="git rev-parse")
    parents, subject, files = _commit_shape(sha)
    content = _git("rev-parse", f"{sha}:{_MEMORY_NAME}", timeout=5).stdout.strip()
    if parents != ([before] if before else []) or subject != SYNC_MESSAGE or files != [_MEMORY_NAME] \
            or content != blob:
        raise _SyncStop("O repositório mudou durante o commit da memória. Nada foi enviado; confira o "
                        "histórico antes de sincronizar de novo.")
    _remember(sha)


# ---------- push ----------

@dataclass(frozen=True)
class _Target:
    """Para onde e o que enviar, resolvido de uma vez: refs completas, URL de push e SHAs."""
    branch: str     # refs/heads/<nome> do HEAD
    merge: str      # refs/heads/<nome> no remoto
    tracking: str   # refs/remotes/... do upstream
    push_url: str
    upstream: str   # SHA do upstream conhecido
    tip: str        # SHA do branch local


def _target() -> _Target:
    branch = _git("symbolic-ref", "--quiet", "HEAD", timeout=5).stdout.strip()
    if not branch.startswith("refs/heads/"):
        raise _SyncStop("O repositório não está num branch (HEAD destacado). A memória foi salva no "
                        "commit local, mas o envio automático foi suspenso.")
    name = branch[len("refs/heads/"):]
    remote = _git("config", "--get", f"branch.{name}.remote", timeout=5).stdout.strip()
    merge = _git("config", "--get", f"branch.{name}.merge", timeout=5).stdout.strip()
    if not remote or remote == "." or not merge.startswith("refs/heads/"):
        raise _SyncStop(f"O branch {name} não tem um branch remoto configurado. A memória foi salva no "
                        "commit local, mas não foi enviada.")
    tracking = _git("for-each-ref", "--format=%(upstream)", branch, timeout=5).stdout.strip()
    upstream = ""
    if tracking.startswith("refs/remotes/"):
        upstream = _git("rev-parse", "--verify", "--quiet", f"{tracking}^{{commit}}", timeout=5).stdout.strip()
    if not upstream:
        raise _SyncStop(f"O branch remoto de {name} ainda não foi baixado. A memória foi salva no "
                        "commit local, mas não foi enviada.")
    urls = _checked("remote", "get-url", "--push", "--all", remote, timeout=5, action="git remote").splitlines()
    if len(urls) != 1:
        raise _SyncStop(f"O remoto {remote} tem mais de um endereço de envio. A memória foi salva no commit "
                        "local, mas o envio automático foi suspenso.")
    tip = _checked("rev-parse", "--verify", f"{branch}^{{commit}}", timeout=5, action="git rev-parse")
    return _Target(branch, merge, tracking, urls[0], upstream, tip)


def _plan(target: _Target) -> list[str]:
    """Commits a enviar (upstream..tip, por SHA). Todos precisam estar no registro do sync."""
    if _git("merge-base", "--is-ancestor", target.upstream, target.tip, timeout=10).returncode != 0:
        raise _SyncStop("O branch local e o remoto divergiram. A memória foi salva no commit local, mas não "
                        "foi enviada; integre as mudanças manualmente.")
    pending = _checked("rev-list", f"{target.upstream}..{target.tip}", timeout=10, action="git rev-list").split()
    recorded = _recorded()
    if any(sha not in recorded or not _is_robin_commit(sha) for sha in pending):
        raise _SyncStop("Há commits locais ainda não enviados sem registro de criação pelo Robin (seus ou de "
                        "uma versão anterior do Robin). A memória foi salva no commit local, mas o envio "
                        "automático foi suspenso para não publicá-los.")
    return pending


def _ensure_unchanged(target: _Target) -> None:
    """Logo antes do push: HEAD, branch, remoto, destino e upstream continuam os validados."""
    try:
        current = _target()
    except _SyncStop:
        current = None
    if current != target:
        raise _SyncStop("O repositório mudou durante a sincronização (branch, HEAD ou remoto). A memória foi "
                        "salva no commit local, mas o envio automático foi suspenso.")


def _push(target: _Target) -> None:
    """Envia exatamente o SHA validado para a URL resolvida (nem o nome do remoto nem o HEAD de agora)."""
    _checked("push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no", target.push_url,
             f"{target.tip}:{target.merge}", timeout=30, action="git push")
    # O push por URL não atualiza o branch remoto local: só avança se ele ainda for o validado.
    _git("update-ref", target.tracking, target.tip, target.upstream, timeout=5)


def sync_git() -> tuple[bool, str]:
    """Commit só do memory.md e push só de commits criados e registrados pelo próprio sync.
    Retorna (sucesso, detalhe).

    - outros arquivos já no índice nunca entram no commit (commit --only);
    - o intervalo a enviar é resolvido por SHA (upstream..tip); cada commit precisa estar no registro
      local de procedência (.git/robin-sync.json): ter o formato do Robin não basta;
    - logo antes do push, branch, HEAD, remoto, destino e upstream são conferidos de novo; o push
      envia o SHA validado para a URL resolvida, sem tags nem submódulos;
    - qualquer falha para sem desfazer nada: nunca force, reset ou rebase."""
    try:
        _commit_memory()
        target = _target()
        if not _plan(target):
            return True, ""  # nada a enviar
        _ensure_unchanged(target)
        _push(target)
    except _SyncStop as stop:
        return False, str(stop)
    except (OSError, subprocess.SubprocessError) as error:
        return False, _redact(f"git indisponível: {error}")
    return True, ""
