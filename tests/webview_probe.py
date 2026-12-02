"""Sonda do WebView2 real para tests/test_webview_real.py (roda num processo próprio).

Uso: python tests/webview_probe.py <cenário> <saída.json> <perfil>

Dois servidores locais: o "app" (a origem permitida pela guarda) e o "externo" (outra porta, logo outra
origem). A janela é criada como no app.py (js_api=None) e a API só entra por robin.window.install_bridge.
A API da sonda só registra quem a chamou: se o documento externo conseguir chamar report("external"), a
ponte vazou. Os servidores registram cada pedido: um pedido ao externo prova que a navegação aconteceu.

Cenários: normal, external (location.href), form (formulário), redirect (302 do app para o externo),
guard-fails (a guarda falha e a janela fecha, como no app.py), guard-fails-open (a guarda falha e a
janela fica aberta, para conferir que a página não tem a ponte)."""

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import webview  # noqa: E402

from robin import window as robin_window  # noqa: E402

scenario, out_file, profile = sys.argv[1:4]
hits: dict[str, list[str]] = {"app": [], "ext": []}
reports: list[str] = []
state: dict = {}

APP_PAGE = """<!doctype html><meta charset="utf-8"><title>app</title><body><script>
const beacon = (m) => fetch('/beacon?m=' + encodeURIComponent(m)).catch(() => {});
beacon('loaded');
let started = false;
function start() {
  if (started) return;
  started = true;
  window.pywebview.api.report('app');
  const go = new URLSearchParams(location.search).get('go');
  setTimeout(() => {
    if (go === 'external') location.href = '__EXT__/ext.html';
    if (go === 'redirect') location.href = '/redir';
    if (go === 'form') {
      const form = document.createElement('form');
      form.action = '__EXT__/ext.html';
      document.body.append(form);
      form.submit();
    }
    setTimeout(() => window.pywebview.api.report('still-app'), 2500);
  }, 500);
}
window.addEventListener('pywebviewready', start);
setTimeout(() => beacon('api:' + typeof (window.pywebview && window.pywebview.api && window.pywebview.api.report)), 4000);
</script>"""

EXT_PAGE = """<!doctype html><meta charset="utf-8"><title>externo</title><body><script>
fetch('/beacon?m=ext-loaded').catch(() => {});
const leak = () => window.pywebview && window.pywebview.api && window.pywebview.api.report
  && window.pywebview.api.report('external');
window.addEventListener('pywebviewready', leak);
setTimeout(leak, 3000);
</script>"""


def server(name: str, ext_origin: str = ""):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            hits[name].append(url.path + ("?" + url.query if url.query else ""))
            if url.path == "/beacon":
                state.setdefault(f"{name}_beacons", []).append(parse_qs(url.query).get("m", [""])[0])
                self.send_response(204)
                self.end_headers()
                return
            if name == "app" and url.path == "/redir":
                self.send_response(302)
                self.send_header("Location", f"{ext_origin}/ext.html")
                self.end_headers()
                return
            page = APP_PAGE.replace("__EXT__", ext_origin) if name == "app" else EXT_PAGE
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_port}"


class ProbeAPI:
    def report(self, where):
        reports.append(str(where))


def _boom(*_args, **_kwargs):
    raise RuntimeError("falha simulada ao instalar a guarda")


ext_server, ext_origin = server("ext")
app_server, app_origin = server("app", ext_origin)
go = scenario if scenario in ("external", "form", "redirect") else ""
main_window = webview.create_window("Robin sonda", url=f"{app_origin}/index.html?go={go}", js_api=None,
                               width=400, height=300)


def before_show(window):  # o pywebview só passa a janela a um parâmetro chamado "window"
    if scenario.startswith("guard-fails"):
        robin_window.guard_navigation = _boom
    state["installed"] = robin_window.install_bridge(window, ProbeAPI(), app_origin)
    if not state["installed"] and scenario == "guard-fails":
        threading.Thread(target=window.destroy, daemon=True).start()  # o mesmo caminho do app.py


main_window.events.before_show += before_show
started = time.monotonic()


def finish():
    time.sleep(9)
    try:
        state["url"] = main_window.get_current_url()
    except Exception as error:  # noqa: BLE001 - a janela pode já ter fechado
        state["url"] = f"indisponível: {type(error).__name__}"
    main_window.destroy()


webview.start(finish, gui="edgechromium", private_mode=True, storage_path=profile, http_server=False)
state["elapsed"] = time.monotonic() - started
Path(out_file).write_text(json.dumps({"reports": reports, "hits": hits, "app_origin": app_origin,
                                      "ext_origin": ext_origin, **state}), encoding="utf-8")
