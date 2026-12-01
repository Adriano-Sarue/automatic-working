import io

import pytest

from conftest import MockLLM, SAMPLE, wait


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_MODE", "saas")
    monkeypatch.setenv("AUTOSOLVER_DATA", str(tmp_path / "dados"))
    monkeypatch.setenv("SECRET_KEY", "teste-segredo-123")
    monkeypatch.setenv("COOKIE_SECURE", "0")
    monkeypatch.setenv("MAX_DOCS_PER_USER", "3")
    for v in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "INVITE_CODE", "ALLOW_SIGNUP"):
        monkeypatch.delenv(v, raising=False)
    from app import config, providers, security
    security._cache.clear(); providers.Router._cooldown.clear()
    mock = MockLLM()
    monkeypatch.setitem(config.CATALOG["openrouter"], "base_url", mock.url)   # "provedor" de teste
    from app.server import create_app
    app = create_app(); app.config["TESTING"] = True
    yield app, mock
    mock.srv.shutdown()


def client_for(app, email, pw="senhasegura1"):
    c = app.test_client()
    r = c.post("/api/auth/signup", json={"email": email, "password": pw})
    assert r.status_code == 200, r.get_json()
    return c


def uid_of(email):
    import sqlite3
    from app import storage
    return sqlite3.connect(str(storage.base_dir() / "users.db")).execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()[0]


def up(c, name="a.txt", data=SAMPLE.encode()):
    return c.post("/api/docs", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")


def test_requires_login(site):
    app, _ = site
    c = app.test_client()
    for path in ("/api/docs", "/api/settings", "/api/usage"):
        r = c.get(path)
        assert r.status_code == 401 and r.get_json()["login_required"]
    assert c.get("/api/health").status_code == 200 and c.get("/").status_code == 200
    me = c.get("/api/me").get_json()
    assert me["mode"] == "saas" and me["user"] is None


def test_signup_login_logout_validation(site):
    app, _ = site
    c = app.test_client()
    assert c.post("/api/auth/signup", json={"email": "ruim", "password": "senhasegura1"}).status_code == 400
    assert c.post("/api/auth/signup", json={"email": "a@b.com", "password": "curta"}).status_code == 400
    assert c.post("/api/auth/signup", json={"email": "A@b.com", "password": "senhasegura1"}).status_code == 200
    assert c.post("/api/auth/signup", json={"email": "a@B.com", "password": "senhasegura1"}).status_code == 400   # duplicado
    assert c.get("/api/docs").status_code == 200
    c.post("/api/auth/logout", json={})
    assert c.get("/api/docs").status_code == 401
    assert c.post("/api/auth/login", json={"email": "a@b.com", "password": "errada123"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "a@b.com", "password": "senhasegura1"}).status_code == 200
    assert c.get("/api/me").get_json()["user"]["email"] == "a@b.com"


def test_login_bruteforce_lockout(site):
    app, _ = site
    client_for(app, "x@y.com")
    c = app.test_client()
    codes = [c.post("/api/auth/login", json={"email": "x@y.com", "password": f"errada{i}!!"}).status_code for i in range(8)]
    assert 429 in codes
    assert c.post("/api/auth/login", json={"email": "x@y.com", "password": "senhasegura1"}).status_code == 429   # até a senha certa é bloqueada


def test_users_are_isolated(site):
    app, _ = site
    a, b = client_for(app, "a@a.com"), client_for(app, "b@b.com")
    doc = up(a).get_json()
    did = doc["id"]
    assert a.get(f"/api/docs/{did}").status_code == 200
    assert b.get(f"/api/docs/{did}").status_code == 404                      # B não enxerga o documento de A
    assert b.get(f"/api/docs/{did}/file").status_code == 404
    assert b.get(f"/api/docs/{did}/export?format=txt").status_code == 404
    assert b.delete(f"/api/docs/{did}").status_code == 404
    assert b.post(f"/api/docs/{did}/analyze", json={"consent": True}).status_code == 404
    assert b.get("/api/docs").get_json()["docs"] == []
    a.put("/api/settings", json={"providers": {"groq": {"api_key": "gsk_CHAVEDEAAAAAAAAAAAAA1234", "enabled": True}}})
    assert b.get("/api/settings").get_json()["providers"]["groq"]["has_key"] is False


def test_keys_encrypted_on_disk_and_hidden(site):
    app, _ = site
    a = client_for(app, "a@a.com")
    r = a.put("/api/settings", json={"providers": {"groq": {"api_key": "gsk_SEGREDOSEGREDOSEGREDO99", "enabled": True}}})
    assert "SEGREDOSEGREDO" not in r.get_data(as_text=True)
    from app import storage
    raw = (storage.base_dir() / "users" / uid_of("a@a.com") / "config.json").read_text()
    assert "SEGREDOSEGREDO" not in raw and "enc:" in raw
    from app import config
    tok = storage.set_user(uid_of("a@a.com"))
    try:
        assert config.load()["providers"]["groq"]["api_key"] == "gsk_SEGREDOSEGREDOSEGREDO99"   # decifra corretamente
    finally:
        storage.reset_user(tok)


def test_no_ssrf_no_local_provider_and_caps(site):
    app, _ = site
    a = client_for(app, "a@a.com")
    r = a.put("/api/settings", json={"providers": {"groq": {"base_url": "http://169.254.169.254/latest", "enabled": True, "api_key": "gsk_xxxxxxxxxxxxxxxxxx"},
                                                   "local": {"enabled": True}}, "limits": {"requests_per_day": 999999}, "primary": "local"})
    pub = r.get_json()
    assert "local" not in pub["providers"] and "local" not in pub["catalog"]
    assert pub["limits"]["requests_per_day"] == 200                          # teto do operador
    from app import config, storage
    tok = storage.set_user(uid_of("a@a.com"))
    try:
        cfg = config.load()
        assert cfg["providers"]["groq"]["base_url"] == config.CATALOG["groq"]["base_url"]
        assert "local" not in config.provider_chain(cfg)
    finally:
        storage.reset_user(tok)


def test_csrf_and_host_rules(site, monkeypatch):
    app, _ = site
    a = client_for(app, "a@a.com")
    assert a.post("/api/docs", json={}, headers={"Origin": "http://evil.com"}).status_code == 403
    assert a.post("/api/docs", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert a.delete("/api/docs", headers={"Origin": "http://evil.com"}).status_code == 403
    ok = a.delete("/api/docs", headers={"Origin": "http://localhost"})        # mesma origem (host do cliente de teste)
    assert ok.status_code == 200
    r = a.get("/")
    assert "Strict-Transport-Security" in r.headers and "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]


def test_allowed_hosts(site, monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", "meusite.com.br")
    from app.server import create_app
    app2 = create_app()
    c = app2.test_client()
    assert c.get("/api/health", headers={"Host": "evil.com"}).status_code == 403
    assert c.get("/api/health", headers={"Host": "meusite.com.br"}).status_code == 200


def test_doc_quota_per_user(site):
    app, _ = site
    a = client_for(app, "a@a.com")
    assert [up(a).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_invite_code_and_closed_signup(site, monkeypatch):
    app, _ = site
    monkeypatch.setenv("INVITE_CODE", "abc")
    c = app.test_client()
    assert c.post("/api/auth/signup", json={"email": "i@i.com", "password": "senhasegura1"}).status_code == 400
    assert c.post("/api/auth/signup", json={"email": "i@i.com", "password": "senhasegura1", "invite": "abc"}).status_code == 200
    monkeypatch.setenv("ALLOW_SIGNUP", "0")
    assert app.test_client().post("/api/auth/signup", json={"email": "j@i.com", "password": "senhasegura1", "invite": "abc"}).status_code == 400


def test_full_pipeline_in_saas_with_background_threads(site):
    app, mock = site
    a = client_for(app, "a@a.com")
    a.put("/api/settings", json={"providers": {"openrouter": {"api_key": "sk-or-fakefakefakefake", "enabled": True, "model": "x/y:free"},
                                               "groq": {"enabled": False}}, "primary": "openrouter"})
    did = up(a).get_json()["id"]
    assert a.post(f"/api/docs/{did}/analyze", json={}).status_code == 428
    assert a.post(f"/api/docs/{did}/analyze", json={"consent": True}).status_code == 200
    assert wait(a, did)["status"] == "analyzed"                              # a thread de fundo enxergou o usuário certo
    assert a.post(f"/api/docs/{did}/answer", json={"prefs": {"auto_review": False}, "consent": True}).status_code == 200
    st = wait(a, did)
    assert st["status"] == "done" and st["questions"][0]["answer"]["letter"] == "B"
    assert a.get(f"/api/docs/{did}/export?format=docx").data[:2] == b"PK"
    assert a.get("/api/usage").get_json()["today"]["requests"] == 5           # consumo contabilizado por usuário
    b = client_for(app, "b@b.com")
    assert b.get("/api/usage").get_json()["today"]["requests"] == 0


def test_paid_provider_blocked_and_no_shared_paid_key(site, monkeypatch):
    app, _ = site
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-operador-pago")           # chave do operador de serviço PAGO
    monkeypatch.setenv("GROQ_API_KEY", "gsk_compartilhada_gratis_123")
    a = client_for(app, "a@a.com")
    p = a.get("/api/settings").get_json()["providers"]
    assert p["claude"]["has_key"] is False                                    # chave paga do operador NÃO é compartilhada
    assert p["groq"]["has_key"] is True and p["groq"]["shared_key"] is True    # gratuita: compartilhada
    assert "operador" not in a.get("/api/settings").get_data(as_text=True)


def test_delete_account_removes_everything(site):
    app, _ = site
    a = client_for(app, "a@a.com")
    up(a)
    from app import storage
    uid_dir = storage.base_dir() / "users" / uid_of("a@a.com")
    assert any(uid_dir.rglob("original.txt"))
    assert a.delete("/api/me", json={"password": "errada"}).status_code == 400
    assert a.delete("/api/me", json={"password": "senhasegura1"}).status_code == 200
    assert not uid_dir.exists(), [str(p) for p in uid_dir.rglob("*")]
    assert a.get("/api/docs").status_code == 401
    assert app.test_client().post("/api/auth/login", json={"email": "a@a.com", "password": "senhasegura1"}).status_code == 401
