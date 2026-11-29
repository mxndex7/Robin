"""Rascunho isolado do chat e gravação somente após confirmação."""

import json
import os
import threading

import pytest
from conftest import Requests
from google.genai import types
from webview import FileDialog

from robin.resume_points import DRAFT_CONTEXT_LIMIT, RESUME_FILE, draft_excerpt


def _context(robin):
    return robin.get_state()["attachments"]["context"]


def _draft():
    yield types.GenerateContentResponse(candidates=[types.Candidate(content=types.ModelContent(
        parts=[types.Part.from_text(text="Próximo passo: testar a importação.")],
    ))])


def test_rascunho_so_le_a_conversa_aberta_e_salva_somente_ao_confirmar(robin_api, files, events):
    robin = robin_api()
    for text in ("CONVERSA-ANTERIOR-SINTETICA", "PROJETO-IMPORTACAO"):
        result = robin.send_message(text)
        events.wait("onDone", result["gen_id"])
        if text.startswith("CONVERSA"):
            robin.new_conversation()
    saved_id = robin.list_conversations()["current"]
    conversation = robin._conversations.get(saved_id)
    request = Requests(robin._gemini)
    request.script(_draft)
    result = robin.prepare_resume_point(_context(robin))
    assert result["summary"] == "Próximo passo: testar a importação."
    assert "PROJETO-IMPORTACAO" in repr(request.texts())
    assert "CONVERSA-ANTERIOR-SINTETICA" not in repr(request.calls)
    assert "Memória de teste" not in request.system_instruction()
    assert not request.calls[0]["config"].tools
    assert robin._conversations.get(saved_id) == conversation
    assert not (files.dir / RESUME_FILE).exists()

    item = robin.save_resume_point("Importação", result["summary"])["item"]
    robin.new_conversation()
    restarted = robin_api()
    assert restarted.list_resume_points()["items"] == [item]
    assert (files.dir / RESUME_FILE).is_file()
    assert not restarted.list_brain()["items"]


def test_rascunho_de_contexto_anterior_e_descartado(robin_api, events, monkeypatch):
    robin = robin_api()
    result = robin.send_message("Ponto no primeiro projeto")
    events.wait("onDone", result["gen_id"])
    started, release = threading.Event(), threading.Event()
    values = []

    def request():
        started.set()
        assert release.wait(5)
        return "Resumo do projeto anterior"

    monkeypatch.setattr(robin._gemini, "resume_request", lambda _excerpt: request)
    old_context = _context(robin)
    worker = threading.Thread(target=lambda: values.append(robin.prepare_resume_point(old_context)), daemon=True)
    worker.start()
    try:
        assert started.wait(5)
        robin.new_conversation()
        assert robin.prepare_resume_point(_context(robin))["code"] == "busy"
    finally:
        release.set()
        worker.join(5)
    assert values[0]["code"] == "resume_context"
    assert not robin.list_resume_points()["items"]


def test_projetos_separados_e_revisao_impede_sobrescrita(robin_api):
    robin = robin_api()
    first = robin.save_resume_point("Projeto Á", "Primeiro resumo")["item"]
    second = robin.save_resume_point("Projeto B", "Outro resumo")["item"]
    assert robin.save_resume_point("projeto a", "Rascunho obsoleto")["code"] == "conflict"
    updated = robin.save_resume_point("Projeto Á", "Resumo revisto", first["id"], first["revision"])["item"]
    assert robin.delete_resume_point(first["id"], first["revision"])["code"] == "conflict"
    assert robin.delete_resume_point(updated["id"], updated["revision"])["ok"]
    assert robin.list_resume_points()["items"] == [second]


def test_dados_invalidos_sao_recusados_e_arquivo_corrompido_preservado(robin_api, files):
    robin = robin_api()
    assert robin.save_resume_point("", "resumo")["code"] == "invalid"
    path = files.dir / RESUME_FILE
    path.write_text("{", encoding="utf-8")
    assert robin.list_resume_points()["code"] == "io"
    assert robin.save_resume_point("Projeto", "Resumo")["code"] == "io"
    assert path.read_text(encoding="utf-8") == "{"


def test_contexto_do_rascunho_tem_limite():
    snippet = draft_excerpt([{"role": "user", "text": "passado"}, {"role": "robin", "text": "a" * (DRAFT_CONTEXT_LIMIT + 10)}])
    assert snippet == [{"papel": "robin", "texto": "a" * DRAFT_CONTEXT_LIMIT}]


@pytest.fixture
def file_point(robin_api, tmp_path):
    if os.name != "nt":
        pytest.skip("A seleção usa o diálogo do Windows.")
    robin = robin_api()
    root = tmp_path / "projeto"
    root.mkdir()
    point = robin.save_resume_point("Importação", "Verifique os testes.")["item"]
    return robin, root, point


def _select_folder(robin, root):
    context = _context(robin)
    robin._window.create_file_dialog = lambda *_args, **_kwargs: (str(root),)
    return context, robin.pick_chat_folder(context)["state"]["project_folder"]["id"]


def _choose_files(robin, root, paths, point, selection):
    def dialog(mode, *, directory, allow_multiple):
        assert mode == FileDialog.OPEN and allow_multiple and directory == str(root)
        return tuple(str(path) for path in paths)
    robin._window.create_file_dialog = dialog
    return robin.choose_resume_files(point["id"], point["revision"], *selection)


def test_compara_arquivo_inteiro_sem_enviar_contexto(file_point, files, monkeypatch):
    robin, root, point = file_point
    changed, same, missing, large = [root / name for name in ("a.txt", "b.txt", "c.txt", "d.txt")]
    changed.write_bytes(b"x" * 45000 + b"1")
    for path in (same, missing, large):
        path.write_text("referência sintética", encoding="utf-8")
    monkeypatch.setattr(robin._gemini, "send", lambda *_args, **_kwargs: pytest.fail("Conferência chamou o provedor"))
    monkeypatch.setattr(robin._gemini, "resume_request", lambda *_: pytest.fail("Conferência pediu rascunho"))
    selection = _select_folder(robin, root)
    point = _choose_files(robin, root, [changed, same, missing, large], point, selection)["item"]
    assert point["tracked_files"] == ["a.txt", "b.txt", "c.txt", "d.txt"] and "snapshot" not in point
    changed.write_bytes(b"x" * 45000 + b"2")
    missing.unlink()
    large.write_bytes(b"z" * (1024 * 1024 + 1))
    point = robin.save_resume_point("Importação", "Resumo revisado.", point["id"], point["revision"])["item"]
    robin.new_conversation()
    assert robin.compare_resume_files(point["id"], point["revision"], *selection)["code"] == "folder_context"
    selection = _select_folder(robin, root)
    result = robin.compare_resume_files(point["id"], point["revision"], *selection)
    assert result == {"ok": True, "files": [
        {"path": "a.txt", "status": "changed"}, {"path": "b.txt", "status": "unchanged"},
        {"path": "c.txt", "status": "missing"}, {"path": "d.txt", "status": "unavailable"},
    ]}
    assert robin.compare_resume_files(point["id"], point["revision"], *selection) == result
    with same.open("ab"):
        locked = robin.compare_resume_files(point["id"], point["revision"], *selection)
        assert locked["files"][1] == {"path": "b.txt", "status": "unavailable"}
    assert robin.compare_resume_files(point["id"], point["revision"], *selection) == result
    data = (files.dir / RESUME_FILE).read_text(encoding="utf-8")
    assert "referência sintética" not in data and str(root) not in data
    assert set(json.loads(data)[point["id"]]["snapshot"]["files"]) == {"a.txt", "b.txt", "c.txt", "d.txt"}


def test_referencia_recusa_arquivos_fora_da_pasta_e_copia_do_projeto(file_point, tmp_path):
    robin, root, point = file_point
    allowed = root / "src.txt"
    allowed.write_text("ok", encoding="utf-8")
    outside = tmp_path / "outro.txt"
    outside.write_text("fora", encoding="utf-8")
    private = root / "memory.md"
    private.write_text("sintético", encoding="utf-8")
    selection = _select_folder(robin, root)
    assert _choose_files(robin, root, [allowed, outside], point, selection)["code"] == "files"
    assert _choose_files(robin, root, [private], point, selection)["code"] == "files"
    assert _choose_files(robin, root, [allowed] * 6, point, selection)["code"] == "file_limit"
    assert robin.list_resume_points()["items"] == [point]
    point = _choose_files(robin, root, [allowed], point, selection)["item"]
    other = tmp_path / "copia" / root.name
    other.mkdir(parents=True)
    (other / allowed.name).write_text("ok", encoding="utf-8")
    selection = _select_folder(robin, other)
    assert robin.compare_resume_files(point["id"], point["revision"], *selection)["code"] == "other_folder"
    assert _choose_files(robin, other, [other / allowed.name], point, selection)["code"] == "other_folder"
    point = robin.clear_resume_files(point["id"], point["revision"])["item"]
    assert not point["tracked_files"] and point["summary"] == "Verifique os testes."
    assert _choose_files(robin, other, [other / allowed.name], point, selection)["ok"]


def test_troca_de_conversa_durante_seletor_descarta_selecao(file_point):
    robin, root, point = file_point
    selection = _select_folder(robin, root)

    def dialog(*_args, **_kwargs):
        robin.new_conversation()
        return (str(root / "fonte.py"),)

    robin._window.create_file_dialog = dialog
    assert robin.choose_resume_files(point["id"], point["revision"], *selection)["code"] == "folder_context"
    assert robin.list_resume_points()["items"] == [point]


def test_adiciona_arquivos_de_outra_subpasta_sem_atualizar_a_referencia_existente(file_point):
    robin, root, point = file_point
    first = root / "entrada.py"
    first.write_text("original", encoding="utf-8")
    tests = root / "tests"
    tests.mkdir()
    second = tests / "test_entrada.py"
    second.write_text("teste", encoding="utf-8")
    selection = _select_folder(robin, root)
    point = _choose_files(robin, root, [first], point, selection)["item"]
    first.write_text("mudou", encoding="utf-8")
    point = _choose_files(robin, root, [second], point, selection)["item"]
    assert point["tracked_files"] == ["entrada.py", "tests/test_entrada.py"]
    result = robin.compare_resume_files(point["id"], point["revision"], *selection)
    assert [item["status"] for item in result["files"]] == ["changed", "unchanged"]
    point = _choose_files(robin, root, [first], point, selection)["item"]
    result = robin.compare_resume_files(point["id"], point["revision"], *selection)
    assert [item["status"] for item in result["files"]] == ["unchanged", "unchanged"]
