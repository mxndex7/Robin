"""Superfície local: o servidor HTTP da interface e a navegação da janela principal.

O servidor é o do próprio pywebview (o mesmo que app.py usa), iniciado de verdade numa porta livre."""

import json
import socket
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from robin import config
from robin.window import app_origin, guard_navigation, install_bridge, is_app_navigation


class _Event:
    """Evento .NET simulado: `+=` acumula handlers."""

    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self, uri):
        args = SimpleNamespace(Uri=uri, Cancel=False)
        for handler in self.handlers:
            handler(None, args)
        return args.Cancel


ORIGIN = app_origin(47822)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:47822/index.html",
    "http://127.0.0.1:47822/index.html?mock#x",
    "http://127.0.0.1:47822",
    "about:blank",
])
def test_navegacao_dentro_da_interface_e_permitida(url):
    assert is_app_navigation(url, ORIGIN)


@pytest.mark.parametrize("url", [
    "https://exemplo.invalid/",
    "http://127.0.0.1:47823/index.html",  # outra porta: outro serviço local
    "http://localhost:47822/index.html",  # outra origem para o navegador
    "http://127.0.0.1:47822@exemplo.invalid/",
    "http://usuario@127.0.0.1:47822/",
    "https://127.0.0.1:47822/",
    "file:///C:/Windows/win.ini",
    "data:text/html,<script>1</script>",
    "javascript:alert(1)",
    "http://127.0.0.1:99999999/",
    "",
])
def test_navegacao_para_fora_e_bloqueada(url):
    assert not is_app_navigation(url, ORIGIN)


def test_guarda_cancela_so_o_que_sai_da_interface(caplog):
    event = _Event()
    window = SimpleNamespace(native=SimpleNamespace(webview=SimpleNamespace(NavigationStarting=event)))
    guard_navigation(window, ORIGIN)
    assert event.fire(f"{ORIGIN}/index.html") is False
    assert event.fire("https://exemplo.invalid/caminho?token=SEGREDOFICTICIO") is True
    assert "SEGREDOFICTICIO" not in caplog.text and "caminho" not in caplog.text
    assert event.fire(object()) is True  # destino ilegível: bloqueia


def _fake_window():
    return SimpleNamespace(_js_api=None, native=SimpleNamespace(webview=SimpleNamespace(NavigationStarting=_Event())))


def test_ponte_so_e_ligada_depois_da_guarda():
    api = object()
    window = _fake_window()
    assert install_bridge(window, api, ORIGIN) is True
    assert window._js_api is api and len(window.native.webview.NavigationStarting.handlers) == 1


def test_falha_na_guarda_deixa_a_janela_sem_ponte(caplog):
    window = SimpleNamespace(_js_api=None, native=SimpleNamespace())  # sem o WebView2: a guarda falha
    assert install_bridge(window, object(), ORIGIN) is False
    assert window._js_api is None
    assert "guarda de navegação não foi instalada" in caplog.text


def test_contrato_do_pywebview_para_a_ponte():
    """install_bridge depende de o pywebview 6.2.1 ler window._js_api na injeção e em cada chamada, e de
    o evento before_show rodar antes da primeira exibição: conferir ao atualizar o pywebview."""
    import inspect
    from importlib.metadata import version

    from webview import util
    from webview.platforms import winforms

    assert version("pywebview") == "6.2.1"
    assert "get_functions(window._js_api)" in inspect.getsource(util.inject_pywebview)
    assert "window._js_api" in inspect.getsource(util.js_bridge_call)
    create = inspect.getsource(winforms.create_window)
    assert create.index("before_show.set()") < create.index("browser.Show()")


def test_app_cria_a_janela_sem_api_e_liga_pela_guarda():
    source = (Path(__file__).resolve().parent.parent / "app.py").read_text(encoding="utf-8")
    assert "js_api=None" in source and "js_api=api" not in source
    assert "install_bridge(window, api, app_origin(port))" in source


def test_links_externos_continuam_abrindo_no_navegador(robin_api, monkeypatch):
    from robin import api as api_module

    opened = []
    monkeypatch.setattr(api_module.webbrowser, "open", opened.append)
    robin = robin_api()
    assert robin.open_external("https://exemplo.invalid/pagina") == {"ok": True}
    assert robin.open_external("javascript:alert(1)")["ok"] is False
    assert opened == ["https://exemplo.invalid/pagina"]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(scope="module")
def ui_server():
    from webview import http

    port = _free_port()
    address, _, server = http.BottleServer.start_server([str(config.UI_DIR / "index.html")], port)
    for _ in range(50):
        try:
            httpx.get(address, timeout=0.2)
            break
        except httpx.HTTPError:
            pass
    return SimpleNamespace(address=address, port=port, server=server)


def test_servidor_serve_a_interface_so_no_loopback(ui_server):
    assert ui_server.address == f"http://127.0.0.1:{ui_server.port}/"
    assert httpx.get(ui_server.address + "index.html", timeout=5).status_code == 200
    try:
        lan = {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        lan = set()
    lan = {ip for ip in lan if not ip.startswith("127.")}
    if not lan:
        pytest.skip("sem endereço IPv4 de rede para conferir")
    for ip in lan:
        with socket.socket() as client:
            client.settimeout(1)
            assert client.connect_ex((ip, ui_server.port)) != 0, f"servidor acessível por {ip}"


@pytest.mark.parametrize("path", ["../app.py", "..%2fapp.py", "%2e%2e/robin/config.py", "../.env"])
def test_servidor_nao_sai_da_pasta_da_interface(ui_server, path):
    response = httpx.get(ui_server.address + path, timeout=5)
    assert response.status_code in (403, 404)
    assert b"import" not in response.content


def test_endpoint_js_api_do_servidor_e_inerte_no_windows(ui_server):
    # No WebView2 a ponte usa WebMessage; o endpoint HTTP do pywebview não tem callback registrado.
    assert ui_server.server.js_callback == {}
    response = httpx.post(ui_server.server.js_api_endpoint, timeout=5,
                          content=json.dumps({"uid": "master", "func_name": "get_settings", "params": "[]"}))
    assert response.status_code == 200 and response.content in (b"", b"null")
