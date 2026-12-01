"""Armazenamento local: pastas, escrita atômica e limpeza automática."""
import contextvars
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


_user = contextvars.ContextVar("autosolver_user", default=None)


def saas() -> bool:
    """Modo SaaS (site com contas de usuário) ou local (um usuário, sem login)."""
    return os.environ.get("APP_MODE", "local").lower() == "saas"


def base_dir() -> Path:
    d = Path(os.environ.get("AUTOSOLVER_DATA") or (ROOT / "dados"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def set_user(uid):
    """Define o usuário da requisição/tarefa atual. Retorna um token para reset_user."""
    return _user.set(uid)


def reset_user(token):
    _user.reset(token)


def current_uid():
    return _user.get()


def data_dir() -> Path:
    """Pasta de dados. No SaaS, cada usuário tem a sua (isolamento total)."""
    d = base_dir()
    if saas():
        uid = _user.get()
        if not uid or not valid_id(uid):
            raise PermissionError("Sem usuário autenticado.")
        d = d / "users" / uid
        if not d.is_dir():      # nunca recria a pasta de quem foi excluído; ela nasce no cadastro
            raise PermissionError("Conta inexistente ou excluída.")
        return d
    d.mkdir(parents=True, exist_ok=True)
    return d


def create_user_dir(uid: str) -> None:
    (base_dir() / "users" / uid).mkdir(parents=True, exist_ok=True)


def all_user_ids():
    """IDs de todos os usuários (SaaS) ou [None] no modo local."""
    if not saas():
        return [None]
    u = base_dir() / "users"
    return [p.name for p in u.iterdir() if p.is_dir() and valid_id(p.name)] if u.exists() else []


def docs_dir() -> Path:
    d = data_dir() / "docs"
    d.mkdir(exist_ok=True)
    return d


_ID_RE = re.compile(r"^[0-9a-f]{12}$")
_lock = threading.RLock()


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def valid_id(x: str) -> bool:
    return bool(x) and bool(_ID_RE.match(x))


def doc_path(doc_id: str) -> Path:
    if not valid_id(doc_id):
        raise ValueError("ID inválido")
    return docs_dir() / doc_id


def write_json(path: Path, obj) -> None:
    """Escrita atômica (nunca deixa arquivo pela metade)."""
    with _lock:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def read_json(path: Path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def secure_file(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def delete_doc(doc_id: str) -> bool:
    p = doc_path(doc_id)
    if p.exists():
        shutil.rmtree(p, ignore_errors=True)
        return True
    return False


def delete_all_docs() -> int:
    n = 0
    for p in docs_dir().iterdir():
        if p.is_dir() and valid_id(p.name):
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    return n


def purge_old(days: int) -> int:
    """Apaga documentos mais antigos que `days` dias (0 = nunca apagar). Usuário atual."""
    if not days or days <= 0:
        return 0
    limit = time.time() - days * 86400
    n = 0
    root = data_dir() / "docs"
    if not root.is_dir():
        return 0
    for p in list(root.iterdir()):
        if p.is_dir() and valid_id(p.name):
            st = read_json(p / "state.json", {}) or {}
            ts = st.get("updated") or p.stat().st_mtime
            if ts < limit:
                shutil.rmtree(p, ignore_errors=True)
                n += 1
    return n
