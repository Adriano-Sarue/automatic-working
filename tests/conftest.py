import json
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class MockLLM:
    """Servidor falso compatível com a API da OpenAI. Serve para testar TODO o encanamento
    do sistema (não mede a qualidade das respostas de uma IA real)."""

    def __init__(self):
        self.fail_models = set()
        self.batch_drop = set()
        self.empty_first = 0
        self.truncate_extract = False
        self.mode = "ok"          # ok | 500 | 401 | 429
        self.delay = 0.0
        self.calls = []
        self.math_wrong_once = set()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.dumps({"data": [{"id": "mock-model"}, {"id": "mock-vision"}, {"id": "gemini-9-flash-image"}, {"id": "orpheus-tts"}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n))
                outer.calls.append(req)
                if outer.delay:
                    time.sleep(outer.delay)
                if req.get("model") in outer.fail_models:
                    self.send_response(503); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "This model is currently experiencing high demand."}}).encode())
                    return
                if req.get("model") == "modelo-velho":
                    self.send_response(404); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "The model `modelo-velho` does not exist or you do not have access to it."}}).encode())
                    return
                if outer.mode != "ok":
                    code = int(outer.mode)
                    self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
                    self.wfile.write(json.dumps({"error": {"message": "falha simulada"}}).encode())
                    return
                text = outer.answer(req)
                if outer.empty_first > 0:
                    outer.empty_first -= 1
                    text = ""
                elif outer.truncate_extract and "EXTRATOR_DE_QUESTOES" in req["messages"][0]["content"]:
                    text = text[: int(len(text) * 0.8)]
                body = json.dumps({"choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def answer(self, req):
        system = req["messages"][0]["content"]
        user = req["messages"][1]["content"]
        if isinstance(user, list):
            user = " ".join(p.get("text", "") for p in user if p.get("type") == "text")
        if "EXTRATOR_DE_QUESTOES" in system:
            return json.dumps(self._extract(user), ensure_ascii=False)
        if "REVISOR" in system:
            revs = []
            for m in re.finditer(r"ID: (q\d+)\n(.*?)(?=\n\n=====|\Z)", user, re.S):
                bad = "REVISAR" in m.group(2) and "Uma revisão" not in m.group(2)
                revs.append({"id": m.group(1), "situacao": "corrigir" if bad else "ok", "alternativa_correta": "A" if bad else None, "observacao": "teste"})
            return "```json\n" + json.dumps({"revisoes": revs}) + "\n```"
        if "RESOLVEDOR" in system and "(LOTE)" in system:
            out = []
            for m in re.finditer(r"ID: (q\d+)\n(.*?)(?=\n\n=====\n\n|\Z)", user, re.S):
                if m.group(1) in self.batch_drop:
                    continue
                d = self._solve(m.group(2), system); d["id"] = m.group(1); out.append(d)
            return json.dumps({"respostas": out}, ensure_ascii=False)
        if "RESOLVEDOR" in system:
            return json.dumps(self._solve(user, system), ensure_ascii=False)
        return "OK"

    def _extract(self, user):
        qs, cur = [], None
        page = 1
        for line in user.split("\n"):
            mp = re.match(r"\[PÁGINA (\d+)\]", line)
            if mp:
                page = int(mp.group(1)); continue
            m = re.match(r"^\s*(\d+)[\).]\s+(.*)", line)
            a = re.match(r"^\s*([A-E])\)\s*(.*)", line)
            if m:
                cur = {"numero": m.group(1), "tipo": "discursiva", "enunciado": m.group(2), "contexto": "", "alternativas": [],
                       "pagina": page, "ancora": " ".join(m.group(2).split()[:8]), "situacao": "ok", "observacao": ""}
                if "ILEGIVEL" in m.group(2):
                    cur["situacao"] = "ilegivel"; cur["observacao"] = "texto borrado"
                qs.append(cur)
            elif a and cur:
                cur["alternativas"].append({"letra": a.group(1), "texto": a.group(2)}); cur["tipo"] = "objetiva"
        return {"instrucoes_documento": "Responda com atenção.", "questoes": qs}

    def _solve(self, user, system):
        stmt = re.search(r"ENUNCIADO:\n(.*?)(?:\n\nALTERNATIVAS:|\n\n[A-Z]|\Z)", user, re.S)
        stmt = stmt.group(1) if stmt else ""
        alts = re.findall(r"^([A-E])\) (.*)$", user, re.M)
        if alts:
            pick = next((l for l, t in alts if "(certa)" in t), alts[0][0])
            if "Uma revisão" in user:
                pick = "A"
            return {"resposta": f"A resposta é {pick}", "alternativa": pick, "explicacao": f"Porque {pick} está certa.", "passos": [],
                    "verificacao": None, "confianca": 0.9, "duvida": None}
        if "calcule" in stmt.lower():
            wrong = "ERRO" in stmt and "conferido por um programa" not in user
            return {"resposta": "O resultado é " + ("15" if wrong else "14"), "alternativa": None, "explicacao": "2+3*4", "passos": ["3*4=12", "12+2=14"],
                    "verificacao": {"expressao": "2+3*4", "resultado": "15" if wrong else "14"}, "confianca": 0.9, "duvida": None}
        return {"resposta": "Resposta discursiva para: " + stmt[:30], "alternativa": None, "explicacao": "Explicação da IA.", "passos": [], "verificacao": None,
                "confianca": 0.8, "duvida": None}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOSOLVER_DATA", str(tmp_path / "dados"))
    for v in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    from app import config, providers
    providers.Router._cooldown.clear()
    mock = MockLLM()
    config.update({"primary": "local", "providers": {"local": {"enabled": True, "base_url": mock.url, "model": "mock-model"},
                                                     "groq": {"enabled": False}, "gemini": {"enabled": False}}})
    yield mock
    mock.srv.shutdown()


@pytest.fixture
def client(env):
    from app.server import create_app
    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def wait(client, doc_id, states=("done", "analyzed", "error", "uploaded"), timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = client.get(f"/api/docs/{doc_id}").get_json()
        if d["status"] in states and not d["busy"]:
            return d
        time.sleep(0.1)
    raise AssertionError("timeout: " + json.dumps(d)[:500])


SAMPLE = """Atividade de Ciências - 7º ano
Responda com atenção.

1. Qual é o planeta mais próximo do Sol?
A) Vênus
B) Mercúrio (certa)
C) Terra
D) Marte

2. Explique por que o céu é azul.

3. Calcule 2 + 3 * 4 e mostre o resultado.

4. Texto ILEGIVEL aqui

5. Qual a capital do Brasil?
A) Brasília (certa)
B) Rio
C) SP
"""


def make_pdf(path, text=SAMPLE):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for line in text.split("\n"):
        c.setFont("Helvetica", 11)
        c.drawString(50, y, line.encode("latin-1", "ignore").decode("latin-1"))
        y -= 16 if line.strip() else 40 if False else 16
    c.save()


def make_docx(path, text=SAMPLE):
    import docx
    d = docx.Document()
    for line in text.split("\n"):
        d.add_paragraph(line)
    d.save(str(path))
