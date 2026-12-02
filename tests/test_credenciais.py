"""Chaves do Gemini e do Supabase: protegidas pelo DPAPI, migradas do .env, nunca expostas pela API nem
pelo log, e o par URL + chave do Supabase sempre gravado e usado como uma unidade.

Só chaves fictícias; a nuvem é sempre a simulada (conftest). O DPAPI é o real, do usuário que roda os
testes, sobre arquivos da pasta temporária de cada teste."""

import json
import logging
import threading

import httpx
import pytest

from robin import api as api_module
from robin import credentials
from robin.credentials import CredentialError, migrate_env, read_secret, read_supabase, write_secret

URL = "https://teste.supabase.co"
OTHER_URL = "https://outro-projeto.supabase.co"
SUPABASE_KEY = "sb_secret_FICTICIA-supabase-9876"
OTHER_KEY = "sb_secret_FICTICIA-outra-4321"
GEMINI_KEY = "AIza-FICTICIA-gemini-5432"
HOST, OTHER_HOST = "teste.supabase.co", "outro-projeto.supabase.co"

OLD_ENV = (
    "# configuração do Robin\n"
    "GEMINI_MODEL=gemini-3.6-flash\n"
    f"GEMINI_API_KEY={GEMINI_KEY}\n"
    "# nuvem\n"
    f"ROBIN_SUPABASE_URL={URL}\n"
    f"ROBIN_SUPABASE_KEY={SUPABASE_KEY}\n"
    "ROBIN_THEME=dark\n"
)
OLD_ENV_WITHOUT_KEYS = (
    "# configuração do Robin\n"
    "GEMINI_MODEL=gemini-3.6-flash\n"
    "# nuvem\n"
    "ROBIN_THEME=dark\n"
)


def _assert_no_secret(*texts):
    joined = "\n".join(str(text) for text in texts)
    for secret in (GEMINI_KEY, SUPABASE_KEY, OTHER_KEY):
        assert secret not in joined


def _boom(*_args, **_kwargs):
    raise OSError("falha simulada")


def _recording(files, monkeypatch):
    """Registra (host, apikey) de cada pedido ao Supabase simulado, inclusive entre reaberturas."""
    seen = []
    inner = files.cloud.transport()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers.get("apikey")))
        return inner.handle_request(request)

    monkeypatch.setattr(api_module, "cloud_transport", lambda: httpx.MockTransport(handler))
    return seen


def _pairs_ok(seen):
    """Cada chave só foi enviada ao endereço do próprio par."""
    return set(seen) <= {(HOST, SUPABASE_KEY), (OTHER_HOST, OTHER_KEY)}


# ---------- a chave do Supabase não vai para outro endereço ----------

def test_chave_salva_nao_vai_para_outra_url(files, robin_api, monkeypatch):
    seen = _recording(files, monkeypatch)
    robin = robin_api()
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    seen.clear()

    refused = robin.set_supabase(OTHER_URL, "")
    assert refused["ok"] is False and refused["code"] == "empty"
    assert not any(host == OTHER_HOST for host, _ in seen)
    assert SUPABASE_KEY not in json.dumps(refused)
    assert read_supabase() == (URL, SUPABASE_KEY)  # a configuração fica

    # A mesma URL (com ou sem /rest/v1) continua reaproveitando a chave salva.
    assert robin.set_supabase(URL + "/rest/v1/", "")["ok"]
    assert (HOST, SUPABASE_KEY) in seen and _pairs_ok(seen)


def test_outra_url_com_chave_digitada_continua_valendo(files, robin_api):
    robin = robin_api()
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    assert robin.set_supabase(OTHER_URL, OTHER_KEY)["ok"]
    assert read_supabase() == (OTHER_URL, OTHER_KEY)


def test_api_e_log_nunca_mostram_as_chaves(files, robin_api, caplog):
    files.env.write_text(f"GEMINI_API_KEY={GEMINI_KEY}\n", encoding="utf-8")
    with caplog.at_level(logging.DEBUG):
        robin = robin_api()
        answers = [robin.get_settings(), robin.get_state(), robin.set_api_key(GEMINI_KEY)]
        answers.append(robin.set_supabase(URL, "chave-errada-FICTICIA"))  # recusada pela nuvem
        answers.append(robin.set_supabase(URL, SUPABASE_KEY))
        answers.append(robin.get_settings())
        answers.append(robin.set_supabase("http://inseguro.invalid", SUPABASE_KEY))
    text = json.dumps(answers, ensure_ascii=False, default=str) + caplog.text
    for secret in (GEMINI_KEY, SUPABASE_KEY, "chave-errada-FICTICIA"):
        assert secret not in text
    assert answers[-2]["key_hint"] == "••••5432" and answers[-2]["supabase_key_hint"] == "••••9876"


# ---------- armazenamento protegido (DPAPI) e migração do .env ----------

def test_instalacao_antiga_migra_sem_pedir_as_chaves_de_novo(files, robin_api, caplog):
    files.env.write_text(OLD_ENV, encoding="utf-8")
    with caplog.at_level(logging.DEBUG):
        robin = robin_api()
        settings = robin.get_settings()

    assert files.env.read_text(encoding="utf-8") == OLD_ENV_WITHOUT_KEYS  # comentários e o resto intactos
    raw = files.credentials.read_bytes()
    assert GEMINI_KEY.encode() not in raw and SUPABASE_KEY.encode() not in raw  # cifrado
    assert read_secret("GEMINI_API_KEY") == GEMINI_KEY and read_supabase() == (URL, SUPABASE_KEY)
    assert settings["key_hint"] == "••••5432" and settings["supabase_key_hint"] == "••••9876"
    assert settings["supabase_url"] == URL
    assert settings["cloud"] is not None and settings["credentials_warning"] == ""
    _assert_no_secret(json.dumps(settings, ensure_ascii=False), caplog.text)


def test_migracao_repetida_e_idempotente(files):
    files.env.write_text(OLD_ENV, encoding="utf-8")
    assert sorted(migrate_env()) == ["GEMINI_API_KEY", "ROBIN_SUPABASE_KEY"]
    saved = files.credentials.read_bytes()
    assert migrate_env() == []
    assert files.credentials.read_bytes() == saved
    assert files.env.read_text(encoding="utf-8") == OLD_ENV_WITHOUT_KEYS

    # Um Robin antigo regravou a mesma chave no .env: sai do .env sem regravar o arquivo protegido.
    files.env.write_text(OLD_ENV_WITHOUT_KEYS + f"GEMINI_API_KEY={GEMINI_KEY}\n", encoding="utf-8")
    assert migrate_env() == ["GEMINI_API_KEY"]
    assert files.credentials.read_bytes() == saved
    # Chave diferente no .env (escrita depois da migração por um exe antigo): ela vale.
    files.env.write_text(OLD_ENV_WITHOUT_KEYS + "GEMINI_API_KEY=AIza-FICTICIA-nova-1111\n", encoding="utf-8")
    assert migrate_env() == ["GEMINI_API_KEY"]
    assert read_secret("GEMINI_API_KEY") == "AIza-FICTICIA-nova-1111"
    assert read_supabase() == (URL, SUPABASE_KEY)
    assert files.env.read_text(encoding="utf-8") == OLD_ENV_WITHOUT_KEYS


def test_credenciais_ausentes(files, robin_api):
    files.env.unlink(missing_ok=True)
    assert migrate_env() == [] and not files.credentials.exists()
    files.env.write_text("GEMINI_MODEL=gemini-3.6-flash\nROBIN_SUPABASE_URL=\nROBIN_SUPABASE_KEY=\n",
                         encoding="utf-8")
    assert migrate_env() == []
    assert files.env.read_text(encoding="utf-8") == "GEMINI_MODEL=gemini-3.6-flash\n"  # só as linhas vazias saíram
    assert not files.credentials.exists() and read_secret("GEMINI_API_KEY") == ""
    assert read_supabase() == ("", "")
    settings = robin_api().get_settings()
    assert settings["key_hint"] == "" and settings["supabase_key_hint"] == ""
    assert settings["credentials_warning"] == ""


@pytest.mark.parametrize("target, message", [
    ("_protect", "proteger"),      # falha na criptografia
    ("atomic_write", "gravar"),    # falha na gravação
    ("_unprotect", "conferidas"),  # falha na recuperação (conferência depois de gravar)
])
def test_falha_na_migracao_preserva_o_env_e_o_app_segue(files, robin_api, monkeypatch, caplog, target, message):
    files.env.write_text(OLD_ENV, encoding="utf-8")
    original = getattr(credentials, target)
    monkeypatch.setattr(credentials, target, _boom)

    with pytest.raises(CredentialError, match=message):
        migrate_env()
    assert files.env.read_text(encoding="utf-8") == OLD_ENV  # nada removido
    assert not files.credentials.exists()  # nada pela metade

    with caplog.at_level(logging.DEBUG):
        robin = robin_api()
        settings = robin.get_settings()
    assert files.env.read_text(encoding="utf-8") == OLD_ENV
    assert message in settings["credentials_warning"]  # erro controlado, visível nas Configurações
    assert settings["key_hint"] == "••••5432" and settings["supabase_key_hint"] == "••••9876"  # do .env
    assert settings["supabase_url"] == URL
    _assert_no_secret(json.dumps(settings, ensure_ascii=False), caplog.text)

    # Na próxima abertura, com o Windows de volta, a migração conclui.
    monkeypatch.setattr(credentials, target, original)
    assert sorted(migrate_env()) == ["GEMINI_API_KEY", "ROBIN_SUPABASE_KEY"]
    assert files.env.read_text(encoding="utf-8") == OLD_ENV_WITHOUT_KEYS
    assert read_secret("GEMINI_API_KEY") == GEMINI_KEY and read_supabase() == (URL, SUPABASE_KEY)


def test_substituir_usar_e_remover_as_chaves(files, robin_api):
    robin = robin_api()
    assert robin.set_api_key(GEMINI_KEY)["ok"]
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    assert robin.set_api_key("AIza-FICTICIA-troca-2222")["key_hint"] == "••••2222"
    assert robin.set_supabase(URL, "sb_secret_FICTICIA-troca-3333")["supabase_key_hint"] == "••••3333"
    env_text = files.env.read_text(encoding="utf-8") if files.env.exists() else ""
    assert "GEMINI_API_KEY" not in env_text and "ROBIN_SUPABASE" not in env_text

    reopened = robin_api().get_settings()  # a próxima abertura lê as chaves protegidas
    assert reopened["key_hint"] == "••••2222" and reopened["supabase_key_hint"] == "••••3333"
    assert reopened["cloud"] is not None and reopened["supabase_url"] == URL

    off = robin.disconnect_supabase()
    assert off["ok"] and off["supabase_key_hint"] == "" and off["supabase_url"] == ""
    assert read_supabase() == ("", "")
    assert read_secret("GEMINI_API_KEY") == "AIza-FICTICIA-troca-2222"
    assert robin_api().get_settings()["cloud"] is None


def test_falha_ao_salvar_chave_nova_mantem_a_anterior(files, robin_api, monkeypatch):
    robin = robin_api()
    assert robin.set_api_key(GEMINI_KEY)["ok"]
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    saved = files.credentials.read_bytes()
    monkeypatch.setattr(credentials, "_protect", _boom)

    result = robin.set_api_key("AIza-FICTICIA-nova-7777")
    assert result["ok"] is False and result["code"] == "credentials"
    cloud = robin.set_supabase(OTHER_URL, OTHER_KEY)
    assert cloud["ok"] is False and cloud["code"] == "credentials"
    answers = json.dumps([result, cloud])
    _assert_no_secret(answers)
    assert "nova-7777" not in answers
    assert files.credentials.read_bytes() == saved
    assert read_supabase() == (URL, SUPABASE_KEY)
    assert robin.get_settings()["key_hint"] == "••••5432"


def test_arquivo_de_outro_usuario_e_guardado_e_as_chaves_podem_ser_configuradas(files, robin_api):
    unreadable = b"bm8tZGUtb3V0cm8tdXN1YXJpbw=="  # não abre com o DPAPI deste usuário
    files.credentials.write_bytes(unreadable)
    robin = robin_api()
    settings = robin.get_settings()
    assert settings["key_hint"] == "" and "Configure-as novamente" in settings["credentials_warning"]

    assert robin.set_api_key(GEMINI_KEY)["ok"]
    assert read_secret("GEMINI_API_KEY") == GEMINI_KEY
    copies = list(files.dir.glob("credenciais.ilegivel-*.bin"))
    assert len(copies) == 1 and copies[0].read_bytes() == unreadable  # nada apagado
    assert robin.get_settings()["credentials_warning"] == ""


def test_write_secret_recusa_nomes_desconhecidos(files):
    with pytest.raises(ValueError):
        write_secret("ROBIN_THEME", "dark")
    with pytest.raises(ValueError):
        write_secret("ROBIN_SUPABASE_KEY", SUPABASE_KEY)  # o Supabase só vai em par
    with pytest.raises(ValueError):
        credentials.write_supabase(URL, "")


# ---------- par URL + chave do Supabase ----------

def _fail_verification(monkeypatch):
    """Falha só na leitura de conferência, depois de o arquivo novo ter sido gravado."""
    original = credentials._decode
    calls = []

    def decode(raw):
        calls.append(raw)
        if len(calls) == 2:  # 1ª: ler o atual para alterar; 2ª: conferir o gravado
            raise ValueError("conferência simulada")
        return original(raw)

    monkeypatch.setattr(credentials, "_decode", decode)


@pytest.mark.parametrize("stage", ["antes", "durante-cifrar", "durante-gravar", "depois"])
def test_falha_ao_trocar_o_par_preserva_o_anterior(files, robin_api, monkeypatch, stage):
    seen = _recording(files, monkeypatch)
    robin = robin_api()
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    saved = files.credentials.read_bytes()

    with monkeypatch.context() as patch:
        if stage == "antes":  # a validação recusa: nada é gravado
            result = robin.set_supabase(OTHER_URL, "chave-recusada-FICTICIA")
        else:
            if stage == "durante-cifrar":
                patch.setattr(credentials, "_protect", _boom)
            elif stage == "durante-gravar":
                patch.setattr(credentials, "atomic_write", _boom)
            else:
                _fail_verification(patch)
            result = robin.set_supabase(OTHER_URL, OTHER_KEY)
    assert result["ok"] is False
    assert files.credentials.read_bytes() == saved  # arquivo anterior intacto (ou restaurado)
    assert read_supabase() == (URL, SUPABASE_KEY)
    settings = robin.get_settings()  # a conexão em memória não mudou
    assert settings["supabase_url"] == URL and settings["supabase_key_hint"] == "••••9876"
    assert robin._cloud.client.url == URL

    seen.clear()
    reopened = robin_api()  # reinício: o par antigo, inteiro
    assert reopened._cloud is not None and reopened._cloud.client.url == URL
    reopened.sync_now()
    assert seen and set(seen) == {(HOST, SUPABASE_KEY)}


def test_reinicio_usa_o_par_novo_inteiro(files, robin_api, monkeypatch):
    seen = _recording(files, monkeypatch)
    robin = robin_api()
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    assert robin.set_supabase(OTHER_URL, OTHER_KEY)["ok"]
    seen.clear()
    reopened = robin_api()
    reopened.sync_now()
    assert seen and set(seen) == {(OTHER_HOST, OTHER_KEY)}


def test_estado_intermediario_sem_par_completo_nao_conecta(files, robin_api, monkeypatch):
    # Versão anterior desta etapa: a chave no arquivo protegido e a URL no .env, gravadas separadas.
    seen = _recording(files, monkeypatch)
    credentials._save({"ROBIN_SUPABASE_KEY": OTHER_KEY})
    files.env.write_text(f"ROBIN_SUPABASE_URL={URL}\n", encoding="utf-8")
    robin = robin_api()
    assert robin._cloud is None and read_supabase() == ("", "")
    assert seen == []  # a chave não foi a lugar nenhum
    assert files.env.read_text(encoding="utf-8") == f"ROBIN_SUPABASE_URL={URL}\n"  # nada apagado
    assert credentials._load() == {"ROBIN_SUPABASE_KEY": OTHER_KEY}
    # Conectar de novo grava o par inteiro e limpa a sobra do .env.
    assert robin.set_supabase(OTHER_URL, OTHER_KEY)["ok"]
    assert read_supabase() == (OTHER_URL, OTHER_KEY) and "ROBIN_SUPABASE" not in files.env.read_text(encoding="utf-8")
    assert _pairs_ok(seen)


@pytest.mark.parametrize("env", [f"ROBIN_SUPABASE_URL={URL}\n", f"ROBIN_SUPABASE_KEY={SUPABASE_KEY}\n"])
def test_par_incompleto_no_env_nao_e_migrado_nem_usado(files, robin_api, monkeypatch, env):
    seen = _recording(files, monkeypatch)
    files.env.write_text(env, encoding="utf-8")
    assert migrate_env() == []
    robin = robin_api()
    assert robin._cloud is None and seen == []
    assert files.env.read_text(encoding="utf-8") == env  # fica onde está


def test_desconectar_com_falha_mantem_a_conexao_e_o_par(files, robin_api, monkeypatch):
    robin = robin_api()
    assert robin.set_supabase(URL, SUPABASE_KEY)["ok"]
    with monkeypatch.context() as patch:
        patch.setattr(credentials, "atomic_write", _boom)
        off = robin.disconnect_supabase()
    assert off["ok"] is False and off["code"] == "credentials"
    assert robin._cloud is not None and read_supabase() == (URL, SUPABASE_KEY)

    assert robin.disconnect_supabase()["ok"]
    assert credentials._load()["ROBIN_SUPABASE_URL"] == ""  # a desconexão é gravada como par vazio
    # Uma sobra de par no .env não é completada nem lida por cima da desconexão gravada.
    files.env.write_text(f"ROBIN_SUPABASE_URL={OTHER_URL}\nROBIN_SUPABASE_KEY={OTHER_KEY}\n", encoding="utf-8")
    assert read_supabase() == ("", "")


def test_conectar_e_desconectar_concorrentes_mantem_o_par_coerente(files, robin_api, monkeypatch):
    seen = _recording(files, monkeypatch)
    robin = robin_api()
    errors = []

    def run(action):
        try:
            for _ in range(4):
                action()
        except Exception as error:  # noqa: BLE001 - o teste junta as exceções das threads
            errors.append(error)

    actions = [lambda: robin.set_supabase(URL, SUPABASE_KEY), lambda: robin.set_supabase(OTHER_URL, OTHER_KEY),
               robin.disconnect_supabase]
    threads = [threading.Thread(target=run, args=(action,)) for action in actions for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert not errors and not any(thread.is_alive() for thread in threads)

    stored = read_supabase()
    assert stored in {("", ""), (URL, SUPABASE_KEY), (OTHER_URL, OTHER_KEY)}
    assert (robin._supabase_url, robin._supabase_key) == stored
    assert (robin._cloud is None) == (stored == ("", ""))
    if robin._cloud is not None:
        assert robin._cloud.client.url == stored[0]
    reopened = robin_api()
    assert (reopened._supabase_url, reopened._supabase_key) == stored
    assert _pairs_ok(seen)
