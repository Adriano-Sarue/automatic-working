import io

from conftest import SAMPLE, wait
from test_saas import client_for, site, uid_of, up  # noqa: F401  (fixture 'site')

EXT = {"Origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}


def bearer(tok):
    return {**EXT, "Authorization": f"Bearer {tok}"}


def test_local_mode_token_flow(client, env):
    assert client.get("/api/ext/token").get_json()["has_token"] is False
    tok = client.post("/api/ext/token", json={}).get_json()["token"]
    assert tok.startswith("rs_") and client.get("/api/ext/token").get_json()["has_token"] is True
    # sem token, origem de extensão é bloqueada (CSRF); com token, passa
    assert client.post("/api/docs", headers=EXT, data={"file": (io.BytesIO(b"1. x\n"), "a.txt")}, content_type="multipart/form-data").status_code == 403
    r = client.post("/api/docs", headers=bearer(tok), data={"file": (io.BytesIO(b"1. x\n"), "a.txt")}, content_type="multipart/form-data")
    assert r.status_code == 200
    assert client.get("/api/me", headers=bearer(tok)).get_json()["via"] == "token"
    # token errado
    assert client.get("/api/docs", headers=bearer("rs_errado")).status_code == 401
    # revogar
    assert client.delete("/api/ext/token").status_code == 200
    assert client.get("/api/docs", headers=bearer(tok)).status_code == 401
    # novo token invalida o anterior
    t1 = client.post("/api/ext/token", json={}).get_json()["token"]
    t2 = client.post("/api/ext/token", json={}).get_json()["token"]
    assert client.get("/api/docs", headers=bearer(t1)).status_code == 401 and client.get("/api/docs", headers=bearer(t2)).status_code == 200


def test_saas_token_is_per_user_and_isolated(site):
    app, _ = site
    a, b = client_for(app, "a@a.com"), client_for(app, "b@b.com")
    ta = a.post("/api/ext/token", json={}).get_json()["token"]
    ext = app.test_client()                                    # sem cookie: só token
    assert ext.get("/api/docs").status_code == 401
    did = ext.post("/api/docs", headers=bearer(ta), data={"file": (io.BytesIO(SAMPLE.encode()), "pagina.txt")}, content_type="multipart/form-data").get_json()["id"]
    assert [d["id"] for d in a.get("/api/docs").get_json()["docs"]] == [did]        # caiu na conta de A
    assert b.get("/api/docs").get_json()["docs"] == []
    assert ext.get(f"/api/docs/{did}", headers=bearer(ta)).status_code == 200
    # o token não gera outro token, e sem login não se cria token
    assert ext.post("/api/ext/token", headers=bearer(ta), json={}).status_code == 403
    assert app.test_client().post("/api/ext/token", json={}).status_code == 401
    # bearer vale por si só: Origin estranha não bloqueia, mas SEM bearer bloqueia
    assert ext.post("/api/docs", headers=EXT, data={}).status_code in (403, 401)
    # excluir conta apaga o token
    assert a.delete("/api/me", json={"password": "senhasegura1"}).status_code == 200
    assert ext.get("/api/docs", headers=bearer(ta)).status_code == 401


def test_saas_extension_full_solve(site):
    app, mock = site
    a = client_for(app, "a@a.com")
    a.put("/api/settings", json={"providers": {"openrouter": {"api_key": "sk-or-fakefakefakefake", "enabled": True, "model": "x/y:free"},
                                               "groq": {"enabled": False}}, "primary": "openrouter"})
    h = bearer(a.post("/api/ext/token", json={}).get_json()["token"])
    e = app.test_client()
    did = e.post("/api/docs", headers=h, data={"file": (io.BytesIO(SAMPLE.encode()), "pagina.txt")}, content_type="multipart/form-data").get_json()["id"]
    info = e.get(f"/api/docs/{did}/consent-info", headers=h).get_json()
    assert info["providers"][0]["id"] == "openrouter"
    assert e.post(f"/api/docs/{did}/analyze", headers=h, json={}).status_code == 428
    assert e.post(f"/api/docs/{did}/analyze", headers=h, json={"consent": True}).status_code == 200
    import time
    for _ in range(100):
        d = e.get(f"/api/docs/{did}", headers=h).get_json()
        if d["status"] == "analyzed" and not d["busy"]:
            break
        time.sleep(0.1)
    assert d["status"] == "analyzed"
    assert e.post(f"/api/docs/{did}/answer", headers=h, json={"prefs": {"auto_review": False}, "consent": True}).status_code == 200
    for _ in range(150):
        d = e.get(f"/api/docs/{did}", headers=h).get_json()
        if d["status"] == "done" and not d["busy"]:
            break
        time.sleep(0.1)
    assert d["status"] == "done" and d["questions"][0]["answer"]["letter"] == "B"
    assert e.delete(f"/api/docs/{did}", headers=h).status_code == 200
