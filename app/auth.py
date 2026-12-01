"""Contas de usuário (SaaS): cadastro, login com senha forte-hasheada, bloqueio de tentativas."""
import hashlib
import re
import secrets
import shutil
import sqlite3
import threading
import time

from werkzeug.security import check_password_hash, generate_password_hash

from . import storage

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
_dummy = generate_password_hash("dummy-password-for-timing")
_lock = threading.Lock()
_fails = {}   # (ip, email) -> [timestamps]
MAX_FAILS, WINDOW = 6, 600


class AuthError(Exception):
    pass


def _db():
    c = sqlite3.connect(str(storage.base_dir() / "users.db"), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS tokens (hash TEXT PRIMARY KEY, uid TEXT NOT NULL, created REAL NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL, created REAL NOT NULL)")
    return c


def norm_email(e):
    return (e or "").strip().lower()


def signup(email, password, invite=""):
    import os
    email = norm_email(email)
    if os.environ.get("ALLOW_SIGNUP", "1") == "0":
        raise AuthError("O cadastro de novas contas está desativado.")
    need = os.environ.get("INVITE_CODE", "")
    if need and invite != need:
        raise AuthError("Código de convite inválido.")
    if not _EMAIL.match(email):
        raise AuthError("E-mail inválido.")
    if len(password or "") < 8:
        raise AuthError("A senha precisa ter pelo menos 8 caracteres.")
    if len(password) > 200:
        raise AuthError("Senha longa demais.")
    uid = storage.new_id()
    try:
        with _db() as c:
            c.execute("INSERT INTO users VALUES (?,?,?,?)", (uid, email, generate_password_hash(password), time.time()))
    except sqlite3.IntegrityError:
        raise AuthError("Este e-mail já está cadastrado.")
    storage.create_user_dir(uid)
    return uid


def _check_rate(key):
    now = time.time()
    with _lock:
        _fails[key] = [t for t in _fails.get(key, []) if now - t < WINDOW]
        if len(_fails[key]) >= MAX_FAILS:
            raise AuthError("Muitas tentativas. Aguarde alguns minutos e tente de novo.")


def login(email, password, ip="?"):
    email = norm_email(email)
    key = (ip, email)
    _check_rate(key)
    with _db() as c:
        row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    ok = check_password_hash(row["pw"] if row else _dummy, password or "")
    if not row or not ok:
        with _lock:
            _fails.setdefault(key, []).append(time.time())
        raise AuthError("E-mail ou senha incorretos.")
    with _lock:
        _fails.pop(key, None)
    return row["id"]


def get(uid):
    with _db() as c:
        r = c.execute("SELECT id,email,created FROM users WHERE id=?", (uid,)).fetchone()
    return dict(r) if r else None


def delete_account(uid, password):
    with _db() as c:
        row = c.execute("SELECT pw FROM users WHERE id=?", (uid,)).fetchone()
        if not row or not check_password_hash(row["pw"], password or ""):
            raise AuthError("Senha incorreta.")
        c.execute("DELETE FROM users WHERE id=?", (uid,))
        c.execute("DELETE FROM tokens WHERE uid=?", (uid,))
    d = storage.base_dir() / "users" / uid
    for _ in range(3):                      # confere e repete (arquivo aberto no Windows, tarefa em curso etc.)
        shutil.rmtree(d, ignore_errors=True)
        if not d.exists():
            break
        time.sleep(0.2)


# ---------------- token pessoal (extensão do Chrome) ----------------
def _h(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def create_token(uid):
    """Gera um novo token (o anterior deixa de valer). O valor só é mostrado uma vez."""
    raw = "rs_" + secrets.token_urlsafe(32)
    with _db() as c:
        c.execute("DELETE FROM tokens WHERE uid=?", (uid,))
        c.execute("INSERT INTO tokens VALUES (?,?,?)", (_h(raw), uid, time.time()))
    return raw


def revoke_token(uid):
    with _db() as c:
        c.execute("DELETE FROM tokens WHERE uid=?", (uid,))


def has_token(uid):
    with _db() as c:
        return c.execute("SELECT 1 FROM tokens WHERE uid=?", (uid,)).fetchone() is not None


def token_user(raw):
    """Retorna o uid dono do token (ou None)."""
    if not raw or not raw.startswith("rs_") or len(raw) > 200:
        return None
    with _db() as c:
        r = c.execute("SELECT uid FROM tokens WHERE hash=?", (_h(raw),)).fetchone()
    return r["uid"] if r else None
