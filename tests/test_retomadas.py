"""Rascunho isolado do chat e gravação somente após confirmação."""

import threading

from conftest import Requests
from google.genai import types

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
