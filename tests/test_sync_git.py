"""Sync Git do memory.md em repositórios temporários (remoto bare + clone como pasta de dados).

A configuração global do Git do usuário fica de fora (GIT_CONFIG_GLOBAL vazio, sem a do sistema):
hooks, assinatura e push.default da máquina não influenciam os testes."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from robin import memory as memory_store

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git não instalado")


def _run(folder: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", *args], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    if check and result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


@pytest.fixture
def repo(tmp_path, files, monkeypatch):
    """Pasta de dados clonada de um remoto bare com um commit inicial em main."""
    empty = tmp_path / "gitconfig-vazio"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)

    remote = tmp_path / "remoto.git"
    _run(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    seed = tmp_path / "semente"
    _run(tmp_path, "clone", "-q", str(remote), str(seed))
    _identity(seed)
    (seed / "memory.md").write_text("# inicial\n", encoding="utf-8")
    (seed / "notas.txt").write_text("notas\n", encoding="utf-8")
    _run(seed, "add", ".")
    _run(seed, "commit", "-q", "-m", "inicial")
    _run(seed, "push", "-q", "origin", "HEAD:main")

    data = files.dir
    shutil.rmtree(data)
    _run(tmp_path, "clone", "-q", "-b", "main", str(remote), str(data))
    _identity(data)
    assert memory_store.git_available()
    return type("Repo", (), {"data": data, "remote": remote})


def _identity(folder: Path) -> None:
    _run(folder, "config", "user.name", "Teste Robin")
    _run(folder, "config", "user.email", "teste@example.invalid")
    _run(folder, "config", "commit.gpgsign", "false")


def _remote_head(repo, ref: str = "main") -> str:
    return _run(repo.remote, "rev-parse", ref)


def _write_memory(repo, text: str) -> None:
    (repo.data / "memory.md").write_text(text, encoding="utf-8")


def _files_in(folder: Path, ref: str = "HEAD") -> list[str]:
    return _run(folder, "diff-tree", "--no-commit-id", "--name-only", "-r", ref).splitlines()


def test_sync_envia_so_a_memoria(repo):
    _write_memory(repo, "# nova memória\n")
    assert memory_store.sync_git() == (True, "")
    head = _run(repo.data, "rev-parse", "HEAD")
    assert _remote_head(repo) == head
    assert _files_in(repo.data) == ["memory.md"]
    assert _run(repo.data, "log", "-1", "--format=%s") == memory_store.SYNC_MESSAGE


def test_sync_sem_mudanca_nao_cria_commit(repo):
    before = _run(repo.data, "rev-parse", "HEAD")
    assert memory_store.sync_git() == (True, "")
    assert _run(repo.data, "rev-parse", "HEAD") == before == _remote_head(repo)


def test_arquivos_ja_no_indice_ficam_fora_do_commit(repo):
    (repo.data / "notas.txt").write_text("rascunho do usuário\n", encoding="utf-8")
    (repo.data / "novo.txt").write_text("arquivo novo\n", encoding="utf-8")
    _run(repo.data, "add", "notas.txt", "novo.txt")
    _write_memory(repo, "# memória\n")

    assert memory_store.sync_git() == (True, "")
    assert _files_in(repo.data) == ["memory.md"]
    # O que o usuário tinha no índice continua lá, intacto e não publicado.
    staged = _run(repo.data, "diff", "--cached", "--name-only").splitlines()
    assert sorted(staged) == ["notas.txt", "novo.txt"]
    assert (repo.data / "notas.txt").read_text(encoding="utf-8") == "rascunho do usuário\n"
    assert _run(repo.remote, "show", "main:notas.txt") == "notas"


def test_commit_local_do_usuario_nao_e_publicado(repo):
    (repo.data / "notas.txt").write_text("trabalho local\n", encoding="utf-8")
    _run(repo.data, "commit", "-q", "-am", "commit do usuário")
    remote_before = _remote_head(repo)
    _write_memory(repo, "# memória\n")

    ok, detail = memory_store.sync_git()
    assert not ok and "sem registro de criação pelo Robin" in detail
    assert _remote_head(repo) == remote_before  # nada publicado
    # A memória ficou no commit local, em cima do commit do usuário.
    assert _run(repo.data, "log", "-1", "--format=%s") == memory_store.SYNC_MESSAGE
    assert _run(repo.data, "log", "-1", "--format=%s", "HEAD~1") == "commit do usuário"


def test_push_matching_nao_publica_outros_branches_nem_tags(repo):
    _run(repo.data, "config", "push.default", "matching")
    _run(repo.data, "config", "push.followTags", "true")
    _run(repo.data, "branch", "outro")
    _run(repo.data, "push", "-q", "origin", "outro")
    _run(repo.data, "switch", "-q", "outro")
    (repo.data / "notas.txt").write_text("só no outro\n", encoding="utf-8")
    _run(repo.data, "commit", "-q", "-am", "commit no outro branch")
    _run(repo.data, "tag", "-a", "v-teste", "-m", "tag local")
    outro_remote = _remote_head(repo, "outro")
    _run(repo.data, "switch", "-q", "main")
    _run(repo.data, "tag", "-a", "v-main", "-m", "tag local no main")

    _write_memory(repo, "# memória\n")
    assert memory_store.sync_git() == (True, "")
    assert _remote_head(repo) == _run(repo.data, "rev-parse", "HEAD")
    assert _remote_head(repo, "outro") == outro_remote
    assert _run(repo.remote, "tag", "--list") == ""


def test_falha_de_rede_guarda_o_commit_e_reenvia_depois(repo):
    url = _run(repo.data, "remote", "get-url", "origin")
    _run(repo.data, "remote", "set-url", "origin", str(repo.data.parent / "remoto-inexistente.git"))
    _write_memory(repo, "# offline\n")

    ok, detail = memory_store.sync_git()
    assert not ok and detail.startswith("git push falhou")
    local = _run(repo.data, "rev-parse", "HEAD")
    assert _files_in(repo.data) == ["memory.md"]
    assert (repo.data / "memory.md").read_text(encoding="utf-8") == "# offline\n"

    # De volta à rede: o commit do Robin que ficou pendente sobe junto com o novo.
    _run(repo.data, "remote", "set-url", "origin", url)
    _write_memory(repo, "# online\n")
    assert memory_store.sync_git() == (True, "")
    assert _remote_head(repo) == _run(repo.data, "rev-parse", "HEAD")
    assert _run(repo.remote, "rev-parse", "main~1") == local


def test_push_recusado_nao_forca_nem_perde_dados(repo, tmp_path):
    other = tmp_path / "outro-clone"
    _run(tmp_path, "clone", "-q", str(repo.remote), str(other))
    _identity(other)
    (other / "notas.txt").write_text("de outro PC\n", encoding="utf-8")
    _run(other, "commit", "-q", "-am", "outro PC")
    _run(other, "push", "-q", "origin", "HEAD:main")
    remote_before = _remote_head(repo)
    _write_memory(repo, "# local\n")

    ok, detail = memory_store.sync_git()
    assert not ok and detail.startswith("git push falhou")
    assert _remote_head(repo) == remote_before  # sem force
    assert (repo.data / "memory.md").read_text(encoding="utf-8") == "# local\n"
    assert _run(repo.data, "log", "-1", "--format=%s") == memory_store.SYNC_MESSAGE


def test_falha_no_commit_nao_perde_a_memoria_nem_o_indice(repo):
    hook = repo.data / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    (repo.data / "notas.txt").write_text("staged\n", encoding="utf-8")
    _run(repo.data, "add", "notas.txt")
    before = _run(repo.data, "rev-parse", "HEAD")
    _write_memory(repo, "# não pode sumir\n")

    ok, detail = memory_store.sync_git()
    assert not ok and detail.startswith("git commit falhou")
    assert _run(repo.data, "rev-parse", "HEAD") == before == _remote_head(repo)
    assert (repo.data / "memory.md").read_text(encoding="utf-8") == "# não pode sumir\n"
    assert "notas.txt" in _run(repo.data, "diff", "--cached", "--name-only").splitlines()


def test_head_destacado_ou_sem_upstream_nao_envia(repo):
    remote_before = _remote_head(repo)
    _run(repo.data, "switch", "-q", "--detach")
    _write_memory(repo, "# destacado\n")
    ok, detail = memory_store.sync_git()
    assert not ok and "HEAD destacado" in detail
    assert _remote_head(repo) == remote_before

    _run(repo.data, "switch", "-q", "-c", "sem-upstream")
    _write_memory(repo, "# sem upstream\n")
    ok, detail = memory_store.sync_git()
    assert not ok and "branch remoto" in detail
    assert _remote_head(repo) == remote_before
    assert _run(repo.remote, "branch", "--list", "sem-upstream") == ""


def _fake_robin_commit(repo, text: str) -> str:
    """Commit do usuário (ou de uma versão antiga do Robin) que imita o formato do sync."""
    _write_memory(repo, text)
    _run(repo.data, "add", "memory.md")
    _run(repo.data, "commit", "-q", "-m", memory_store.SYNC_MESSAGE)
    return _run(repo.data, "rev-parse", "HEAD")


def test_commit_que_imita_o_robin_nao_e_publicado(repo):
    remote_before = _remote_head(repo)
    fake = _fake_robin_commit(repo, "# imitação\n")
    assert memory_store._is_robin_commit(fake)  # o formato é idêntico...
    _write_memory(repo, "# memória\n")

    ok, detail = memory_store.sync_git()
    assert not ok and "sem registro de criação pelo Robin" in detail  # ...mas não há procedência
    assert _remote_head(repo) == remote_before
    assert fake not in memory_store._recorded()


def test_historico_de_versao_anterior_sem_registro_fica_local(repo):
    # Sync antigo: commits no formato do Robin, sem o .git/robin-sync.json.
    remote_before = _remote_head(repo)
    _fake_robin_commit(repo, "# versão anterior\n")
    assert not (repo.data / ".git" / "robin-sync.json").exists()
    ok, detail = memory_store.sync_git()
    assert not ok and "versão anterior do Robin" in detail
    assert _remote_head(repo) == remote_before


def test_registro_fica_fora_da_arvore_de_trabalho(repo):
    _write_memory(repo, "# memória\n")
    assert memory_store.sync_git() == (True, "")
    head = _run(repo.data, "rev-parse", "HEAD")
    record = repo.data / ".git" / "robin-sync.json"
    assert json.loads(record.read_text(encoding="utf-8")) == {"commits": [head]}
    assert _run(repo.data, "status", "--porcelain") == ""


def _after_plan(monkeypatch, action):
    """Executa `action` entre a validação do intervalo e a conferência final antes do push."""
    original = memory_store._plan

    def plan(target):
        pending = original(target)
        action()
        return pending

    monkeypatch.setattr(memory_store, "_plan", plan)


@pytest.mark.parametrize("change", ["commit", "branch", "remoto"])
def test_mudanca_entre_validacao_e_push_suspende_o_envio(repo, tmp_path, monkeypatch, change):
    remote_before = _remote_head(repo)
    other = tmp_path / "outro-remoto.git"
    _run(tmp_path, "clone", "-q", "--bare", str(repo.remote), str(other))

    def act():
        if change == "commit":
            (repo.data / "notas.txt").write_text("commit no meio\n", encoding="utf-8")
            _run(repo.data, "commit", "-q", "-am", "commit do usuário no meio")
        elif change == "branch":
            _run(repo.data, "switch", "-q", "-c", "outro", "--track", "origin/main")
        else:
            _run(repo.data, "remote", "set-url", "origin", str(other))

    _after_plan(monkeypatch, act)
    _write_memory(repo, "# memória\n")
    ok, detail = memory_store.sync_git()
    assert not ok and "mudou durante a sincronização" in detail
    assert _remote_head(repo) == remote_before
    assert _run(other, "rev-parse", "main") == remote_before


def test_push_envia_exatamente_o_commit_validado(repo, monkeypatch):
    original = memory_store._push
    sneaked = []

    def push(target):
        # Depois da última conferência: um commit novo no branch não pode pegar carona.
        (repo.data / "notas.txt").write_text("carona\n", encoding="utf-8")
        _run(repo.data, "commit", "-q", "-am", "carona")
        sneaked.append(_run(repo.data, "rev-parse", "HEAD"))
        original(target)

    monkeypatch.setattr(memory_store, "_push", push)
    _write_memory(repo, "# memória\n")
    assert memory_store.sync_git() == (True, "")
    validated = _run(repo.data, "rev-parse", "HEAD~1")
    assert _remote_head(repo) == validated != sneaked[0]
    assert _run(repo.data, "log", "-1", "--format=%s", validated) == memory_store.SYNC_MESSAGE


def test_head_que_muda_durante_o_commit_nao_e_registrado(repo, monkeypatch):
    original = memory_store._git

    def git(*args, timeout):
        result = original(*args, timeout=timeout)
        if args[0] == "commit":  # outro processo commita logo depois do Robin
            (repo.data / "notas.txt").write_text("logo depois\n", encoding="utf-8")
            original("commit", "-q", "-am", memory_store.SYNC_MESSAGE, timeout=timeout)
        return result

    remote_before = _remote_head(repo)
    monkeypatch.setattr(memory_store, "_git", git)
    _write_memory(repo, "# memória\n")
    ok, detail = memory_store.sync_git()
    assert not ok and "mudou durante o commit" in detail
    assert memory_store._recorded() == set()
    assert _remote_head(repo) == remote_before


def test_detalhe_do_erro_nao_expoe_credencial_da_url():
    text = "fatal: unable to access 'https://usuario:ghp_SEGREDOFICTICIO@github.com/x/y.git/': erro"
    redacted = memory_store._redact(text)
    assert "SEGREDOFICTICIO" not in redacted and "usuario" not in redacted
    assert "https://***@github.com/x/y.git/" in redacted
