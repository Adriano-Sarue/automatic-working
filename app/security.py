"""Segredo do servidor e criptografia das chaves de API guardadas em disco (SaaS)."""
import base64
import hashlib
import os
import secrets

from . import storage

_cache = {}


def secret_key() -> str:
    """SECRET_KEY do ambiente; se não houver, gera e guarda uma (instância única)."""
    if "k" in _cache:
        return _cache["k"]
    k = os.environ.get("SECRET_KEY")
    if not k:
        f = storage.base_dir() / "secret.key"
        if f.exists():
            k = f.read_text().strip()
        else:
            k = secrets.token_urlsafe(48)
            f.write_text(k)
            storage.secure_file(f)
    _cache["k"] = k
    return k


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("keys:" + secret_key()).encode()).digest()))


def encrypt(text: str) -> str:
    if not text:
        return ""
    return "enc:" + _fernet().encrypt(text.encode()).decode()


def decrypt(text: str) -> str:
    if not text or not text.startswith("enc:"):
        return text or ""
    try:
        return _fernet().decrypt(text[4:].encode()).decode()
    except Exception:
        return ""   # segredo mudou: o usuário precisa cadastrar a chave de novo
