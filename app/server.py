"""Servidor local (Flask). Escuta SOMENTE em 127.0.0.1 — ninguém na rede consegue acessar."""
import mimetypes
import os
import re
import sys
from pathlib import Path

from flask import Flask, jsonify, request, send_file, send_from_directory, session

from . import auth, config, docs, export, extract, ocr, providers, security, storage
from .providers import LLMError

STATIC = Path(__file__).resolve().parent / "static"


def _purge_all():
    for uid in storage.all_user_ids():
        tok = storage.set_user(uid) if uid else None
        try:
            storage.purge_old(config.load().get("retention_days", 0))
        except Exception:
            pass
        finally:
            if tok is not None:
                storage.reset_user(tok)


def create_app():
    import threading
    import time
    app = Flask(__name__, static_folder=None)
    SAAS = storage.saas()
    max_mb = int(os.environ.get("MAX_UPLOAD_MB", 25 if SAAS else 60))
    app.config["MAX_CONTENT_LENGTH"] = max_mb * 1024 * 1024 + 1024 * 1024
    extract.MAX_BYTES = max_mb * 1024 * 1024
    if SAAS:
        app.secret_key = security.secret_key()
        app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                          SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "1") != "0",
                          PERMANENT_SESSION_LIFETIME=14 * 86400)
        if os.environ.get("TRUST_PROXY", "0") == "1":      # atrás de Caddy/Nginx/Render/etc.
            from werkzeug.middleware.proxy_fix import ProxyFix
            app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    docs.recover()
    _purge_all()
    if SAAS:
        def loop():
            while True:
                time.sleep(3600)
                _purge_all()
        threading.Thread(target=loop, daemon=True).start()
    allowed_hosts = [h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip()]
    LOCAL = ("127.0.0.1", "localhost", "[::1]")

    # ---------------- segurança ----------------
    @app.before_request
    def guard():
        host = (request.host or "").split(":")[0].lower()
        if SAAS:
            if allowed_hosts and host not in allowed_hosts:
                return jsonify(error="Acesso negado."), 403
        elif host not in LOCAL:
            return jsonify(error="Acesso negado."), 403          # bloqueia DNS-rebinding
        # ---- token pessoal (extensão do Chrome): autentica pelo cabeçalho, sem cookie ----
        request._utok = None
        request._bearer = False
        authz = request.headers.get("Authorization", "")
        if authz.startswith("Bearer "):
            uid = auth.token_user(authz[7:].strip())
            if not uid:
                return jsonify(error="Token inválido ou revogado. Gere outro no site (Configurações → Extensão).", login_required=True), 401
            if SAAS and not auth.get(uid):
                return jsonify(error="Conta inexistente.", login_required=True), 401
            request._bearer = True
            if SAAS:
                request._utok = storage.set_user(uid)
            if request.path.startswith("/api/ext/token"):
                return jsonify(error="O token não pode gerar outro token."), 403
            return None     # token não é enviado automaticamente por sites → seguro contra CSRF
        if request.method in ("POST", "PUT", "DELETE"):
            origin = request.headers.get("Origin")
            if origin:
                ohost = re.sub(r"^https?://", "", origin).lower()
                ok = (ohost == (request.host or "").lower()) if SAAS else (ohost.split(":")[0] in LOCAL)
                if not ok:
                    return jsonify(error="Origem não permitida."), 403   # bloqueia sites externos (CSRF)
            elif SAAS and request.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
                return jsonify(error="Origem não permitida."), 403
            if request.path.startswith("/api/") and request.content_length and not request.is_json \
                    and not request.mimetype == "multipart/form-data":
                return jsonify(error="Tipo de conteúdo inválido."), 415
        # ---- autenticação (SaaS) ----
        if SAAS and request.path.startswith("/api/") and not request.path.startswith(("/api/auth/", "/api/health", "/api/me")):
            uid = session.get("uid")
            if not uid or not auth.get(uid):
                return jsonify(error="Faça login para continuar.", login_required=True), 401
            request._utok = storage.set_user(uid)

    @app.teardown_request
    def _cleanup(exc):
        tok = getattr(request, "_utok", None)
        if tok is not None:
            storage.reset_user(tok)

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        if SAAS:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if not request.path.startswith("/api/docs/") or not request.path.endswith("/file"):
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
                "frame-src 'self'; object-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        return resp

    def err(msg, code=400, **extra):
        return jsonify(error=msg, **extra), code

    def body():
        return request.get_json(silent=True) or {}

    def guarded(fn):
        """Converte exceções conhecidas em respostas JSON amigáveis."""
        def wrapper(*a, **kw):
            try:
                return fn(*a, **kw)
            except docs.NeedConsent as e:
                return err("É preciso autorizar o envio do documento para a IA.", 428, need_consent=e.info)
            except docs.Busy as e:
                return err(str(e), 409)
            except KeyError:
                return err("Item não encontrado.", 404)
            except extract.ExtractError as e:
                return err(str(e), 422)
            except (ValueError, LLMError) as e:
                return err(str(e), 400)
        wrapper.__name__ = fn.__name__
        return wrapper

    def check_id(doc_id):
        if not storage.valid_id(doc_id) or not (storage.doc_path(doc_id) / "state.json").exists():
            raise KeyError(doc_id)

    # ---------------- páginas ----------------
    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/api/health")
    def health():
        return jsonify(ok=True)

    # ---------------- contas ----------------
    @app.get("/api/me")
    def me():
        if request._bearer:
            u = auth.get(auth.token_user(request.headers["Authorization"][7:].strip())) if SAAS else {"email": "local"}
            return jsonify(mode="saas" if SAAS else "local", user={"email": u["email"]} if u else None, via="token")
        if not SAAS:
            return jsonify(mode="local", user={"email": "local"})
        u = auth.get(session.get("uid")) if session.get("uid") else None
        return jsonify(mode="saas", user={"email": u["email"]} if u else None,
                       signup=os.environ.get("ALLOW_SIGNUP", "1") != "0", invite=bool(os.environ.get("INVITE_CODE")))

    def need_saas():
        if not SAAS:
            raise KeyError("auth")

    @app.post("/api/auth/signup")
    @guarded
    def signup():
        need_saas()
        b = body()
        try:
            uid = auth.signup(b.get("email"), b.get("password"), b.get("invite", ""))
        except auth.AuthError as e:
            return err(str(e), 400)
        session.clear(); session.permanent = True; session["uid"] = uid
        return jsonify(user={"email": auth.norm_email(b.get("email"))})

    @app.post("/api/auth/login")
    @guarded
    def login():
        need_saas()
        b = body()
        try:
            uid = auth.login(b.get("email"), b.get("password"), request.remote_addr or "?")
        except auth.AuthError as e:
            return err(str(e), 429 if "tentativas" in str(e) else 401)
        session.clear(); session.permanent = True; session["uid"] = uid
        return jsonify(user={"email": auth.norm_email(b.get("email"))})

    @app.post("/api/auth/logout")
    def logout():
        session.clear()
        return jsonify(ok=True)

    @app.delete("/api/me")
    @guarded
    def delete_me():
        need_saas()
        uid = session.get("uid")
        if not uid:
            return err("Faça login para continuar.", 401)
        try:
            auth.delete_account(uid, body().get("password"))
        except auth.AuthError as e:
            return err(str(e), 400)
        session.clear()
        return jsonify(ok=True)

    # ---------------- extensão do Chrome ----------------
    def ext_uid():
        if not SAAS:
            return "local"
        uid = session.get("uid")
        if not uid or not auth.get(uid):
            raise PermissionError
        return uid

    @app.get("/api/ext/token")
    def ext_status():
        try:
            return jsonify(has_token=auth.has_token(ext_uid()))
        except PermissionError:
            return jsonify(error="Faça login para continuar.", login_required=True), 401

    @app.post("/api/ext/token")
    def ext_create():
        try:
            return jsonify(token=auth.create_token(ext_uid()))
        except PermissionError:
            return jsonify(error="Faça login para continuar.", login_required=True), 401

    @app.delete("/api/ext/token")
    def ext_revoke():
        try:
            auth.revoke_token(ext_uid())
        except PermissionError:
            return jsonify(error="Faça login para continuar.", login_required=True), 401
        return jsonify(ok=True)

    # ---------------- documentos ----------------
    @app.get("/api/docs")
    def list_docs():
        return jsonify(docs=docs.list_docs())

    @app.post("/api/docs")
    @guarded
    def upload():
        f = request.files.get("file")
        if not f or not f.filename:
            return err("Nenhum arquivo enviado.")
        if SAAS and len(docs.list_docs()) >= int(os.environ.get("MAX_DOCS_PER_USER", 30)):
            return err("Limite de documentos atingido. Exclua algum documento do histórico para enviar outro.", 429)
        st = docs.create(f.filename, f.read())
        return jsonify(docs.public(st))

    @app.get("/api/docs/<doc_id>")
    @guarded
    def get_doc(doc_id):
        check_id(doc_id)
        return jsonify(docs.public(docs.load(doc_id)))

    @app.delete("/api/docs/<doc_id>")
    @guarded
    def del_doc(doc_id):
        check_id(doc_id)
        if docs.is_busy(doc_id):
            try:
                docs.control(doc_id, "cancel")
            except docs.Busy:
                pass
        storage.delete_doc(doc_id)
        return jsonify(ok=True)

    @app.delete("/api/docs")
    @guarded
    def del_all():
        for d in docs.list_docs():
            try:
                docs.control(d["id"], "cancel")
            except docs.Busy:
                pass
        return jsonify(deleted=storage.delete_all_docs())

    @app.get("/api/docs/<doc_id>/file")
    @guarded
    def original_file(doc_id):
        check_id(doc_id)
        st = docs.load(doc_id)
        p = storage.doc_path(doc_id) / f"original{st['ext']}"
        mt = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        resp = send_file(p, mimetype=mt, as_attachment=False, download_name=st["name"])
        resp.headers["Content-Security-Policy"] = "sandbox"
        return resp

    @app.get("/api/docs/<doc_id>/page/<int:n>.png")
    @guarded
    def page_image(doc_id, n):
        check_id(doc_id)
        p = storage.doc_path(doc_id) / "pages" / f"p{n}.png"
        if not p.exists():
            raise KeyError("page")
        return send_file(p, mimetype="image/png")

    @app.get("/api/docs/<doc_id>/text")
    @guarded
    def doc_text(doc_id):
        check_id(doc_id)
        pages = docs.content(doc_id)["pages"]
        return jsonify(text="\n\n".join(p["text"] for p in pages)[:300000])

    @app.get("/api/docs/<doc_id>/consent-info")
    @guarded
    def consent_info(doc_id):
        check_id(doc_id)
        return jsonify(docs.consent_info(doc_id))

    @app.post("/api/docs/<doc_id>/analyze")
    @guarded
    def analyze(doc_id):
        check_id(doc_id)
        b = body()
        docs.start_analyze(doc_id, bool(b.get("consent")), local=bool(b.get("local")),
                           auto_prefs=(b.get("prefs") or {}) if b.get("auto") else None)
        return jsonify(docs.public(docs.load(doc_id)))

    @app.post("/api/docs/<doc_id>/answer")
    @guarded
    def answer(doc_id):
        check_id(doc_id)
        b = body()
        only = b.get("only") if isinstance(b.get("only"), list) else None
        docs.start_answer(doc_id, b.get("prefs") or {}, bool(b.get("consent")), only)
        return jsonify(docs.public(docs.load(doc_id)))

    @app.post("/api/docs/<doc_id>/review")
    @guarded
    def review(doc_id):
        check_id(doc_id)
        docs.start_review(doc_id, bool(body().get("consent")))
        return jsonify(docs.public(docs.load(doc_id)))

    @app.post("/api/docs/<doc_id>/<action>")
    @guarded
    def control(doc_id, action):
        check_id(doc_id)
        if action not in ("pause", "resume", "cancel"):
            raise KeyError(action)
        docs.control(doc_id, action)
        return jsonify(docs.public(docs.load(doc_id)))

    @app.put("/api/docs/<doc_id>/questions/<qid>")
    @guarded
    def edit_q(doc_id, qid):
        check_id(doc_id)
        docs.edit_question(doc_id, qid, body())
        return jsonify(docs.public(docs.load(doc_id)))

    @app.post("/api/docs/<doc_id>/questions/<qid>/redo")
    @guarded
    def redo(doc_id, qid):
        check_id(doc_id)
        b = body()
        docs.start_redo(doc_id, qid, b.get("instruction"), bool(b.get("second_opinion")), bool(b.get("consent")))
        return jsonify(docs.public(docs.load(doc_id)))

    @app.get("/api/docs/<doc_id>/export")
    @guarded
    def do_export(doc_id):
        check_id(doc_id)
        fmt = request.args.get("format", "original")
        path, mime, name = export.export(doc_id, fmt)
        return send_file(path, mimetype=mime, as_attachment=True, download_name=name)

    # ---------------- configurações ----------------
    @app.get("/api/settings")
    def get_settings():
        out = config.public_view(config.load())
        out["ocr"] = ocr.available()
        return jsonify(out)

    @app.put("/api/settings")
    @guarded
    def put_settings():
        return jsonify(config.public_view(config.update(body())))

    @app.post("/api/settings/test/<pid>")
    @guarded
    def test_provider(pid):
        if pid not in config.CATALOG:
            raise KeyError(pid)
        cfg = config.load()
        p = cfg["providers"][pid]
        if config.is_paid(pid, p) and not cfg["allow_paid"]:
            return err("Este provedor/modelo é PAGO. Autorize serviços pagos nas configurações antes de testar (o teste faz 1 chamada de poucos tokens).", 402)
        if not p.get("api_key") and not config.CATALOG[pid].get("no_key"):
            return err("Cadastre a chave de API primeiro.")
        try:
            reply = providers.test_provider(pid, p)
        except LLMError as e:
            return err(str(e), 502, kind=e.kind)
        return jsonify(ok=True, reply=reply)

    @app.get("/api/settings/models/<pid>")
    @guarded
    def models(pid):
        if pid not in config.CATALOG:
            raise KeyError(pid)
        p = config.load()["providers"][pid]
        if not p.get("api_key") and not config.CATALOG[pid].get("no_key"):
            return err("Cadastre a chave de API primeiro.")
        try:
            return jsonify(models=providers.list_models(pid, p))
        except LLMError as e:
            return err(str(e), 502, kind=e.kind)

    @app.get("/api/usage")
    def usage():
        cfg = config.load()
        return jsonify(today=config.usage_today(), limits=cfg["limits"])

    return app


def main(port=None, open_browser=True):
    import threading
    import webbrowser
    import socket
    port = int(port or os.environ.get("PORT", 5055))
    for candidate in range(port, port + 20):          # se a porta estiver ocupada, usa a próxima
        with socket.socket() as sk:
            if sk.connect_ex(("127.0.0.1", candidate)) != 0:
                port = candidate
                break
    import logging
    from flask import cli
    cli.show_server_banner = lambda *a, **k: None
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    app = create_app()
    url = f"http://127.0.0.1:{port}"
    print(f"\n  Automatic Study System rodando em {url}\n  (feche esta janela para encerrar o programa)\n")
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


if __name__ == "__main__":
    main(*(sys.argv[1:2]))
