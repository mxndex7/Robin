"""Backup portátil, decisão de conflitos e restauração antes de abrir os dados."""
import json
import os
import zipfile
from uuid import uuid4

import pytest

from robin import backup
from robin.backup import BACKUP_DIR, BACKUP_SUFFIX, PREVIOUS_BACKUP, BackupError, Backups, apply_pending
from robin.brain import LocalStore, now_iso
from robin.captures import CaptureStore
from robin.conversations import ConversationStore
from robin.resume_points import ResumePoints


def _conversation(text, *, record=None, profile=None):
    when = now_iso()
    user = {"id": str(uuid4()), "role": "user", "text": text, "created_at": when}
    if profile:
        user["actions"] = {"provider": "chatgpt", "profile": profile}
    return {"id": record or str(uuid4()), "title": text, "created_at": when,
            "updated_at": when, "messages": [user]}


@pytest.fixture
def dados(tmp_path):
    source = tmp_path / "origem"
    target = tmp_path / "destino"
    source.mkdir()
    target.mkdir()
    seed = tmp_path / "modelo.md"
    seed.write_text("# Modelo de núcleo\n", encoding="utf-8")
    archive = tmp_path / ("Robin" + BACKUP_SUFFIX)
    return source, target, seed, archive


def test_backup_portatil_preserva_dados_sem_levar_as_credenciais(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("Núcleo fictício\n", encoding="utf-8")
    item = LocalStore(source / "brain.json").add("Lembrança", ["pessoal"], status="pending")
    capture = CaptureStore(source / "capturas.json").add("Anotação")
    point = ResumePoints(source / "retomadas.json").save("Projeto Lua", "Próxima etapa")
    gemini = _conversation("Gemini")
    chatgpt = _conversation("ChatGPT", profile="a" * 64)
    conversations = ConversationStore(source / "conversas")
    conversations.save(gemini)
    conversations.save(chatgpt)
    for name in (".env", "chatgpt-session.bin", "sync.json", "sync-conversas.json", "robin.log"):
        (source / name).write_text("credencial-sintetica", encoding="utf-8")
    Backups(source, seed).export(archive)
    with zipfile.ZipFile(archive) as package:
        assert set(package.namelist()) == {
            "manifest.json", "memory.md", "brain.json", "capturas.json", "retomadas.json",
            f"conversas/{gemini['id']}.json", f"conversas/{chatgpt['id']}.chatgpt",
        }
    (target / "memory.md").write_bytes(seed.read_bytes())
    (target / ".env").write_text("CONFIGURACAO_FICTICIA=1", encoding="utf-8")
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    assert {group: result["new"] for group, result in plan["summary"].items()} == {
        "core": 1, "memory": 1, "captures": 1, "resume_points": 1, "conversations": 2,
    }
    manager.stage(plan["token"], [])
    assert (target / "memory.md").read_bytes() == seed.read_bytes()
    assert apply_pending(target, cloud_connected=False)["state"] == "restored"
    assert (target / ".env").read_text(encoding="utf-8") == "CONFIGURACAO_FICTICIA=1"
    assert not (target / "chatgpt-session.bin").exists()
    assert (target / "memory.md").read_text(encoding="utf-8") == "Núcleo fictício\n"
    assert LocalStore(target / "brain.json").get(item["id"]) == item
    assert CaptureStore(target / "capturas.json").list(False) == [capture]
    assert ResumePoints(target / "retomadas.json").list() == [point]
    assert ConversationStore(target / "conversas").get(gemini["id"]) == gemini
    assert ConversationStore(target / "conversas").get(chatgpt["id"]) == chatgpt
    assert manager.status()["previous"]
    assert not manager.status()["pending"]
    assert apply_pending(target, cloud_connected=False) is None
    repeated = manager.preview(archive)
    assert all(result["same"] for result in repeated["summary"].values())
    with pytest.raises(BackupError, match="Nenhuma mudança"):
        manager.stage(repeated["token"], [])


def test_backup_resolve_por_grupo_e_preserva_identidade_da_conversa(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("Núcleo da origem", encoding="utf-8")
    (target / "memory.md").write_text("Núcleo do destino", encoding="utf-8")
    old = ResumePoints(target / "retomadas.json").save("PROJETO CÉU", "Versão neste PC")
    ResumePoints(source / "retomadas.json").save("projeto ceu", "Versão no backup")
    historic = _conversation("Origem", profile="a" * 64)
    existing = _conversation("Destino", record=historic["id"], profile="b" * 64)
    ConversationStore(source / "conversas").save(historic)
    ConversationStore(target / "conversas").save(existing)
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    assert plan["summary"]["core"]["conflicts"] == 1
    assert plan["summary"]["conversations"]["protected"] == 1
    assert plan["summary"]["resume_points"]["examples"] == [["Versão neste PC", "Versão no backup"]]
    manager.stage(plan["token"], ["resume_points", "conversations"])
    assert apply_pending(target, cloud_connected=False)["state"] == "restored"
    assert (target / "memory.md").read_text(encoding="utf-8") == "Núcleo do destino"
    points = ResumePoints(target / "retomadas.json").list()
    assert len(points) == 1 and points[0]["id"] == old["id"] and points[0]["summary"] == "Versão no backup"
    assert ConversationStore(target / "conversas").get(existing["id"]) == existing


@pytest.mark.skipif(os.name != "nt", reason="Nomes no disco do Windows")
def test_backup_conta_arquivo_de_conversa_com_extensao_maiuscula_como_conflito(dados):
    source, target, seed, archive = dados
    incoming = _conversation("Versão do backup")
    local = _conversation("Versão deste PC", record=incoming["id"])
    ConversationStore(source / "conversas").save(incoming)
    folder = target / "conversas"
    folder.mkdir()
    path = folder / f"{local['id']}.JSON"
    path.write_text(json.dumps(local), encoding="utf-8")
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    assert plan["summary"]["conversations"]["conflicts"] == 1
    manager.stage(plan["token"], ["conversations"])
    assert apply_pending(target, cloud_connected=False)["state"] == "restored"
    with zipfile.ZipFile(target / BACKUP_DIR / PREVIOUS_BACKUP) as previous:
        assert json.loads(previous.read(f"conversas/{local['id']}.json")) == local
    assert ConversationStore(folder).get(local["id"]) == incoming


@pytest.mark.parametrize("reverse", [False, True])
def test_colisao_entre_pontos_de_retomada_independe_da_ordem(dados, reverse):
    source, target, seed, archive = dados
    item = ResumePoints(target / "retomadas.json").save("Alpha", "Ponto original")
    renamed = {**item, "project": "Beta"}
    other = {**item, "id": str(uuid4()), "summary": "Outro ponto Alpha"}
    both = [renamed, other]
    if reverse:
        both.reverse()
    (source / "retomadas.json").write_text(json.dumps({v["id"]: v for v in both}), encoding="utf-8")
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    assert plan["summary"]["resume_points"]["protected"] == 1
    manager.stage(plan["token"], ["resume_points"])
    assert apply_pending(target, cloud_connected=False)["state"] == "restored"
    assert ResumePoints(target / "retomadas.json").list() == [renamed]


def test_indice_com_muitos_arquivos_cabe_no_mesmo_formato_de_leitura(dados):
    _, _, _, archive = dados
    content = {f"conversas/{uuid4()}.json": b"{}" for _ in range(9000)}
    backup._archive(archive, content)
    loaded, _ = backup._unarchive(archive)
    assert loaded == content


def test_exportar_nucleo_da_nuvem_sem_duplicar_memoria(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("Núcleo local antigo", encoding="utf-8")
    store = LocalStore(source / "brain.json")
    store.add("Núcleo na nuvem", ["núcleo"], pinned=True)
    store.add("Item normal", [])
    Backups(source, seed).export(archive, cloud_core=True)
    with zipfile.ZipFile(archive) as package:
        assert package.read("memory.md").decode() == "Núcleo na nuvem"
        assert [item["content"] for item in json.loads(package.read("brain.json"))["items"]] == ["Item normal"]


@pytest.mark.parametrize("name", ["../memory.md", ".env", "conversas\\fora.json", "C:/conversas/a.json"])
def test_backup_rejeita_entradas_fora_da_lista(dados, name):
    _, target, seed, archive = dados
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("manifest.json", "{}")
        package.writestr(name, "injetado")
    with pytest.raises(BackupError, match="inesperados"):
        Backups(target, seed).preview(archive)
    assert list(target.iterdir()) == []


def test_backup_rejeita_indice_alterado_e_json_invalido(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("original", encoding="utf-8")
    Backups(source, seed).export(archive)
    with zipfile.ZipFile(archive) as package:
        manifest = package.read("manifest.json")
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("manifest.json", manifest)
        package.writestr("memory.md", "alterado")
    with pytest.raises(BackupError, match="integridade"):
        Backups(target, seed).preview(archive)
    backup._archive(archive, {"capturas.json": b'[{"text": false}]'})
    with pytest.raises(BackupError, match="formato"):
        Backups(target, seed).preview(archive)


def test_backup_recusa_versao_desconhecida_e_catalogo_invalido(dados):
    _, target, seed, archive = dados
    with zipfile.ZipFile(archive, "w") as package:
        package.writestr("manifest.json", '{"format":"robin-backup","version":9,"sha256":{}}')
    with pytest.raises(BackupError, match="incompatível"):
        Backups(target, seed).preview(archive)
    original = archive.read_bytes()
    archive.write_bytes(original[:-22] + b"0" * 22)
    with pytest.raises(BackupError, match="índice"):
        Backups(target, seed).preview(archive)


def test_backup_detecta_alteracao_apos_previa_e_apos_agendamento(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("No backup", encoding="utf-8")
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    local = target / "memory.md"
    local.write_text("Salvo depois da prévia", encoding="utf-8")
    with pytest.raises(BackupError, match="mudaram"):
        manager.stage(plan["token"], ["core"])
    plan = manager.preview(archive)
    manager.stage(plan["token"], ["core"])
    local.write_text("Salvo depois de agendar", encoding="utf-8")
    assert apply_pending(target, cloud_connected=False)["state"] == "failed"
    assert local.read_text(encoding="utf-8") == "Salvo depois de agendar"
    manager.cancel()
    assert not manager.status()["pending"]


def test_backup_nao_aplica_com_supabase_conectado(dados):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("No backup", encoding="utf-8")
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    manager.stage(plan["token"], [])
    assert "Supabase" in apply_pending(target, cloud_connected=True)["message"]
    assert not (target / "memory.md").exists()
    assert manager.status()["pending"]


def test_restore_desfaz_parcial_em_caso_de_erro(dados, monkeypatch):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("Novo núcleo", encoding="utf-8")
    (target / "memory.md").write_bytes(b"Antigo nucleo\r\n")
    capture = CaptureStore(source / "capturas.json").add("Nova captura")
    conversation = _conversation("Nova conversa")
    ConversationStore(source / "conversas").save(conversation)
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    manager.stage(plan["token"], ["core"])
    write = backup.atomic_write

    def failing(path, text, prefix):
        if path.name == f"{conversation['id']}.json":
            assert CaptureStore(target / "capturas.json").list(False) == [capture]
            raise OSError("falha fictícia")
        write(path, text, prefix)

    monkeypatch.setattr(backup, "atomic_write", failing)
    assert apply_pending(target, cloud_connected=False)["state"] == "failed"
    assert (target / "memory.md").read_bytes() == b"Antigo nucleo\r\n"
    assert not (target / "capturas.json").exists()
    assert not (target / BACKUP_DIR / "aplicando.zip").exists()
    assert (target / BACKUP_DIR / PREVIOUS_BACKUP).is_file()


def test_proxima_abertura_desfaz_restauracao_interrompida(dados, monkeypatch):
    source, target, seed, archive = dados
    (source / "memory.md").write_text("Novo núcleo", encoding="utf-8")
    CaptureStore(source / "capturas.json").add("Nova captura")
    (target / "memory.md").write_text("Núcleo antigo", encoding="utf-8")
    Backups(source, seed).export(archive)
    manager = Backups(target, seed)
    plan = manager.preview(archive)
    manager.stage(plan["token"], ["core"])
    write = backup.atomic_write

    def interrupted(path, text, prefix):
        if path.name == "capturas.json":
            raise KeyboardInterrupt
        write(path, text, prefix)

    with monkeypatch.context() as patch:
        patch.setattr(backup, "atomic_write", interrupted)
        with pytest.raises(KeyboardInterrupt):
            apply_pending(target, cloud_connected=False)
    assert (target / "memory.md").read_text(encoding="utf-8") == "Novo núcleo"
    assert apply_pending(target, cloud_connected=False)["state"] == "failed"
    assert (target / "memory.md").read_text(encoding="utf-8") == "Núcleo antigo"


@pytest.mark.skipif(os.name != "nt", reason="Diálogo nativo do Windows")
def test_api_usa_dialogo_do_windows_e_aplica_em_nova_instancia(robin_api, files, tmp_path, monkeypatch):
    from webview import FileDialog
    from webview.util import parse_file_type

    archive = tmp_path / ("transferencia" + BACKUP_SUFFIX)
    api = robin_api()
    api.save_capture("Só no ZIP de teste")
    dialogs = []

    def selected(kind, **kwargs):
        assert parse_file_type(kwargs["file_types"][0])[1] == "*.zip"
        dialogs.append(kind)
        return (str(archive),)

    monkeypatch.setattr(api._window, "create_file_dialog", selected, raising=False)
    assert api.get_settings()["backup_available"]
    assert api.export_backup()["ok"]
    (files.dir / "capturas.json").unlink()
    plan = api.preview_backup()["preview"]
    assert api.stage_backup_restore(plan["token"], [])["ok"]
    assert api.backup_status()["pending"]
    assert apply_pending(files.dir, cloud_connected=False)["state"] == "restored"
    assert robin_api().list_captures()["items"][0]["text"] == "Só no ZIP de teste"
    assert dialogs == [FileDialog.SAVE, FileDialog.OPEN]
