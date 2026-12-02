"""WebView2 de verdade (pywebview 6.2.1): guarda de navegação e ponte Python no ciclo de vida real.

Abre janelas, por isso só roda com ROBIN_WEBVIEW_TESTS=1. Cada cenário é um processo próprio
(tests/webview_probe.py) com perfil do WebView2, pasta de dados e LOCALAPPDATA temporários: o perfil e os
dados reais do Robin nunca são tocados."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE = Path(__file__).resolve().parent / "webview_probe.py"

pytestmark = pytest.mark.skipif(
    os.environ.get("ROBIN_WEBVIEW_TESTS") != "1" or sys.platform != "win32",
    reason="WebView2 real: defina ROBIN_WEBVIEW_TESTS=1 (abre janelas)",
)


def _probe(tmp_path, scenario: str) -> dict:
    env = {key: value for key, value in os.environ.items() if not key.startswith("ROBIN_")}
    env.update(ROBIN_DATA_DIR=str(tmp_path / "dados"), LOCALAPPDATA=str(tmp_path / "local"))
    out = tmp_path / "saida.json"
    subprocess.run([sys.executable, str(PROBE), scenario, str(out), str(tmp_path / "perfil")],
                   cwd=ROOT, env=env, capture_output=True, timeout=90, check=False)
    assert out.exists(), "a sonda não terminou"
    return json.loads(out.read_text(encoding="utf-8"))


def test_carregamento_inicial_tem_a_ponte(tmp_path):
    result = _probe(tmp_path, "normal")
    assert result["installed"] is True
    assert result["reports"][:1] == ["app"]
    assert "api:function" in result["app_beacons"]
    assert result["hits"]["ext"] == []


@pytest.mark.parametrize("scenario", ["external", "form", "redirect"])
def test_navegacao_para_fora_nao_carrega_documento_externo_com_a_ponte(tmp_path, scenario):
    result = _probe(tmp_path, scenario)
    assert result["installed"] is True
    assert "external" not in result["reports"]           # o documento externo nunca falou com a API
    assert "ext-loaded" not in result.get("ext_beacons", [])  # nem chegou a rodar
    assert result["reports"] == ["app", "still-app"]      # a janela continuou na interface
    assert result["url"].startswith(result["app_origin"] + "/")
    if scenario == "redirect":
        assert "/redir" in result["hits"]["app"]
    # Observado no WebView2 real: cancelar no NavigationStarting não impede o pedido HTTP de sair
    # (o externo recebe o GET do documento), só o carregamento. Ver os riscos no relatório.
    assert set(result["hits"]["ext"]) <= {"/ext.html"}


def test_falha_da_guarda_fecha_a_janela_sem_ponte(tmp_path):
    result = _probe(tmp_path, "guard-fails")
    assert result["installed"] is False
    assert result["reports"] == []
    assert result["elapsed"] < 8  # fechou sozinha, antes do tempo limite da sonda
    assert result["hits"]["ext"] == []


def test_falha_da_guarda_deixa_a_pagina_sem_a_ponte(tmp_path):
    result = _probe(tmp_path, "guard-fails-open")  # mesmo se a janela não fechasse
    assert result["installed"] is False
    assert result["reports"] == []
    assert "api:undefined" in result["app_beacons"]
