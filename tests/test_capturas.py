from concurrent.futures import ThreadPoolExecutor

import pytest

from robin.captures import CAPTURE_LIMIT, CAPTURES_FILE


def test_captura_offline_persiste_e_pode_ser_resolvida(robin_api, monkeypatch, files, events):
    robin = robin_api()
    monkeypatch.setattr(robin, "_provider_ready", lambda _provider: False)
    monkeypatch.setattr(robin._gemini, "send", lambda *_args, **_kwargs: pytest.fail("Captura chamou o provedor"))
    first = robin.save_capture("  Rever orçamento  ")["item"]
    second = robin.save_capture("Teste do lembrete")["item"]
    assert robin.list_captures()["items"] == [second, first]
    assert robin.list_conversations()["items"] == []
    assert robin.list_brain()["items"] == []
    assert (files.dir / CAPTURES_FILE).is_file()
    assert events.wait("onCapturesChanged") == {}

    restarted = robin_api()
    assert restarted.set_capture_resolved(first["id"], True)["ok"]
    assert restarted.set_capture_resolved(first["id"], True)["ok"]
    assert restarted.list_captures()["items"] == [second]
    assert restarted.list_captures(True)["items"][0]["text"] == "Rever orçamento"
    assert restarted.set_capture_resolved(first["id"], False)["ok"]
    assert restarted.list_captures(True)["items"] == []


def test_captura_invalida_e_arquivo_danificado(robin_api, files):
    robin = robin_api()
    assert robin.save_capture(" ")["code"] == "invalid_capture"
    assert robin.save_capture("x" * (CAPTURE_LIMIT + 1))["code"] == "invalid_capture"
    assert robin.set_capture_resolved("ausente", True)["code"] == "not_found"
    path = files.dir / CAPTURES_FILE
    path.write_text("{", encoding="utf-8")
    assert robin.save_capture("Novo")["code"] == "io"
    assert robin.list_captures()["code"] == "io"
    assert path.read_text(encoding="utf-8") == "{"


def test_capturas_concorrentes_preservam_todas_as_anotacoes(robin_api):
    robin = robin_api()
    notes = [f"Anotação {index}" for index in range(16)]
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert all(item["ok"] for item in pool.map(robin.save_capture, notes))
    assert {item["text"] for item in robin.list_captures()["items"]} == set(notes)
