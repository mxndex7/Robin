"""Chaves do Gemini e do Supabase protegidas pelo Windows (DPAPI no escopo do usuário).

Tudo fica em CREDENTIALS_FILE (JSON cifrado pelo DPAPI, em base64), nunca no .env: a chave do Gemini e o
par URL + chave do Supabase. O par é uma unidade: os dois valores são gravados juntos, na mesma troca
atômica do arquivo, e nunca são combinados com valores de outra origem (uma URL antiga com uma chave
nova, por exemplo). Desconectar grava o par vazio, que também vale como decisão (um .env antigo não o
ressuscita).

Uma instalação antiga com os valores no .env é migrada na abertura: grava, confere a leitura e só então
remove as linhas migradas do .env (o resto do arquivo fica como está). Se algo falhar, o arquivo
protegido volta ao que era, o .env não é tocado e os valores continuam valendo de lá.

O DPAPI amarra o arquivo ao usuário do Windows: em outro usuário ou outro PC ele não abre e as chaves
precisam ser configuradas de novo. Nenhuma mensagem deste módulo leva o valor de uma chave."""

import base64
import binascii
import json
import logging
import threading
import time

from dotenv import unset_key

from . import config
from .brain import atomic_write
from .chatgpt_auth import _windows_secret

logger = logging.getLogger("robin.credentials")

SECRET_KEYS = (config.ENV_API_KEY, config.ENV_SUPABASE_KEY)
_SUPABASE = (config.ENV_SUPABASE_URL, config.ENV_SUPABASE_KEY)
_lock = threading.RLock()


class CredentialError(Exception):
    """Falha ao proteger, gravar ou abrir as credenciais. A mensagem pode ir para a interface."""


def _protect(data: bytes) -> bytes:
    return _windows_secret(data, protect=True)


def _unprotect(data: bytes) -> bytes:
    return _windows_secret(data, protect=False)


def _decode(raw: bytes) -> dict[str, str]:
    saved = json.loads(_unprotect(base64.b64decode(raw, validate=True)))
    if not isinstance(saved, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in saved.items()):
        raise ValueError("formato inválido")
    return saved


def _load() -> dict[str, str]:
    """Credenciais protegidas; {} se o arquivo não existe. Ilegível (outro usuário ou PC, arquivo
    danificado): CredentialError."""
    path = config.CREDENTIALS_FILE
    try:
        if not path.exists():
            return {}
        return _decode(path.read_bytes())
    except (OSError, ValueError, TypeError, binascii.Error) as error:
        raise CredentialError("O Windows não conseguiu abrir as chaves salvas. Configure-as novamente.") from error


def _load_for_update() -> dict[str, str]:
    """Valores atuais para alterar; um arquivo ilegível é guardado à parte (nada é apagado)."""
    try:
        return _load()
    except CredentialError:
        path = config.CREDENTIALS_FILE
        copy = path.with_name(f"{path.stem}.ilegivel-{time.strftime('%Y%m%d-%H%M%S')}{path.suffix}")
        try:
            path.replace(copy)
        except OSError as error:
            raise CredentialError("Não foi possível guardar as chaves com segurança.") from error
        logger.warning("Credenciais ilegíveis guardadas em %s", copy.name)
        return {}


def _restore(previous) -> None:
    """Volta o arquivo protegido ao que era antes de uma gravação que não pôde ser conferida."""
    path = config.CREDENTIALS_FILE
    try:
        if previous is None:
            path.unlink(missing_ok=True)
        else:
            atomic_write(path, previous.decode("ascii"), ".credenciais-")
    except (OSError, UnicodeDecodeError):
        logger.error("Não foi possível restaurar as credenciais anteriores", exc_info=True)


def _save(values: dict[str, str]) -> None:
    """Cifra, grava numa única troca atômica e confere que o arquivo abre com os mesmos valores. Falha
    em qualquer etapa: CredentialError, com o arquivo anterior preservado (ou restaurado)."""
    path = config.CREDENTIALS_FILE
    try:
        previous = path.read_bytes() if path.exists() else None
    except OSError as error:
        raise CredentialError("Não foi possível ler as chaves protegidas. Nada foi alterado.") from error
    try:
        protected = _protect(json.dumps(values, sort_keys=True).encode("utf-8"))
    except OSError as error:
        raise CredentialError("O Windows não conseguiu proteger as chaves. Nada foi alterado.") from error
    try:
        atomic_write(path, base64.b64encode(protected).decode("ascii"), ".credenciais-")
    except OSError as error:
        raise CredentialError("Não foi possível gravar as chaves protegidas. Nada foi alterado.") from error
    try:
        if _decode(path.read_bytes()) != values:
            raise ValueError("conteúdo divergente")
    except (OSError, ValueError, TypeError, binascii.Error) as error:
        _restore(previous)
        raise CredentialError("As chaves protegidas não puderam ser conferidas depois de gravadas. "
                              "As anteriores foram mantidas.") from error


def _remove_from_env(names) -> None:
    """Tira só as linhas destas chaves do .env (comentários e outras variáveis ficam)."""
    env = config.read_env()
    for name in names:
        if name in env:
            unset_key(str(config.ENV_FILE), name, quote_mode="never")


def _tidy_env(names) -> None:
    """Limpeza do .env depois de o arquivo protegido já valer: falha só vai para o log (o protegido
    tem precedência sobre o que sobrar no .env)."""
    try:
        _remove_from_env(names)
    except OSError:
        logger.warning("As credenciais foram protegidas, mas o .env não pôde ser limpo", exc_info=True)


# ---------- Gemini ----------

def read_secret(name: str) -> str:
    """Chave do Gemini: a protegida ou, numa instalação ainda não migrada (ou cuja migração falhou), a
    do .env. Para o Supabase, use read_supabase (o par)."""
    with _lock:
        try:
            value = _load().get(name, "")
        except CredentialError:
            logger.warning("Credenciais protegidas ilegíveis; usando o .env, se houver", exc_info=True)
            value = ""
        return (value or config.read_env().get(name, "")).strip()


def write_secret(name: str, value: str) -> None:
    """Grava (ou, com valor vazio, remove) a chave do Gemini e só depois tira a dela do .env.
    Falha: CredentialError, sem mexer no .env nem nas chaves já salvas."""
    if name != config.ENV_API_KEY:
        raise ValueError(f"chave desconhecida: {name}")
    value = (value or "").strip()
    with _lock:
        values = _load_for_update()
        if value:
            values[name] = value
        else:
            values.pop(name, None)
        _save(values)
        _tidy_env([name])


# ---------- Supabase (par URL + chave) ----------

def read_supabase() -> tuple[str, str]:
    """(url, chave) do Supabase, sempre do mesmo lugar e gravados juntos; ("", "") sem par completo.

    - arquivo protegido com o par: o par;
    - arquivo protegido com qualquer valor do Supabase, mas incompleto (ou o par vazio da desconexão):
      nenhum par, sem completar com o .env;
    - nada do Supabase no arquivo protegido (instalação não migrada ou migração que falhou): o par do
      .env, se estiver completo."""
    with _lock:
        try:
            values = _load()
        except CredentialError:
            logger.warning("Credenciais protegidas ilegíveis; usando o .env, se houver", exc_info=True)
            values = {}
        if any(name in values for name in _SUPABASE):
            url, key = (values.get(name, "").strip() for name in _SUPABASE)
        else:
            env = config.read_env()
            url, key = (env.get(name, "").strip() for name in _SUPABASE)
        return (url, key) if url and key else ("", "")


def write_supabase(url: str, key: str) -> None:
    """Grava o par (os dois juntos, numa única troca atômica) ou, com os dois vazios, a desconexão.
    Falha: CredentialError, com o par anterior intacto."""
    url, key = (url or "").strip(), (key or "").strip()
    if bool(url) != bool(key):
        raise ValueError("URL e chave do Supabase vão juntas")
    with _lock:
        values = _load_for_update()
        values.update(zip(_SUPABASE, (url, key)))
        _save(values)
        _tidy_env(_SUPABASE)


# ---------- migração e conferência ----------

def migrate_env() -> list[str]:
    """Move do .env para o arquivo protegido a chave do Gemini e o par do Supabase (este só completo,
    e os dois juntos). Idempotente; devolve os nomes das chaves migradas. O valor do .env vale sobre o
    protegido: só um Robin antigo o escreveria depois de uma migração. Um par incompleto no .env não é
    migrado nem combinado com nada (fica onde está, com um aviso no log). Falha: CredentialError, com o
    .env e o arquivo protegido intactos."""
    with _lock:
        env = config.read_env()
        updates: dict[str, str] = {}
        remove: list[str] = []

        api_key = env.get(config.ENV_API_KEY, "").strip()
        if api_key:
            updates[config.ENV_API_KEY] = api_key
        if config.ENV_API_KEY in env:
            remove.append(config.ENV_API_KEY)

        url, key = (env.get(name, "").strip() for name in _SUPABASE)
        if url and key:
            updates.update(zip(_SUPABASE, (url, key)))
        if bool(url) == bool(key):
            remove.extend(name for name in _SUPABASE if name in env)
        else:
            logger.warning("Configuração antiga do Supabase incompleta no .env: não foi migrada; "
                           "conecte de novo nas Configurações.")

        if updates:
            values = _load_for_update()
            if any(values.get(name) != value for name, value in updates.items()):
                _save({**values, **updates})
        if remove:
            try:
                _remove_from_env(remove)
            except OSError as error:
                raise CredentialError("As chaves foram protegidas, mas o .env não pôde ser atualizado.") from error
        migrated = [name for name in updates if name in SECRET_KEYS]
        if migrated:
            logger.info("Credenciais migradas do .env para o armazenamento protegido: %s", ", ".join(migrated))
        return migrated


def check_credentials() -> None:
    """Confere que o arquivo protegido abre (CredentialError se não abrir)."""
    with _lock:
        _load()
