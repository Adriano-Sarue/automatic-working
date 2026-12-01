import hashlib
import io
import time

import pytest

from app import config, storage
from conftest import SAMPLE, make_docx, make_pdf, wait


def upload(client, name, data):
    r = client.post("/api/docs", data={"file": (io.BytesIO(data), name)}, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def full_run(client, name, data, prefs=None):
    d = upload(client, name, data)
    r = client.post(f"/api/docs/{d['id']}/analyze", json={})
    assert r.status_code == 428                                  # sem autorização não envia nada
    assert env_calls(client) == 0
    assert client.post(f"/api/docs/{d['id']}/analyze", json={"consent": True}).status_code == 200
    st = wait(client, d["id"])
    assert st["status"] == "analyzed", st
    r = client.post(f"/api/docs/{d['id']}/answer", json={"prefs": prefs or {}, "consent": True})
    assert r.status_code == 200, r.get_json()
    return wait(client, d["id"])


def env_calls(client):
    return len(getattr(client, "_mock", None).calls) if getattr(client, "_mock", None) else 0


@pytest.fixture
def cl(client, env):
    client._mock = env
    return client


def sample_bytes(kind):
    import tempfile, pathlib
    t = pathlib.Path(tempfile.mkdtemp())
    if kind == "txt":
        return SAMPLE.encode()
    p = t / f"a.{kind}"
    (make_pdf if kind == "pdf" else make_docx)(p)
    return p.read_bytes()


def test_txt_full_flow_and_exports(cl, env):
    st = full_run(cl, "atividade.txt", sample_bytes("txt"), {"length": "curta"})
    assert st["status"] == "done"
    qs = st["questions"]
    assert [q["number"] for q in qs] == ["1", "2", "3", "4", "5"]
    assert qs[0]["answer"]["letter"] == "B"
    assert "Alternativa correta: B) Mercúrio" in qs[0]["answer"]["text"]
    assert qs[2]["answer"]["verification"]["status"] == "ok"            # cálculo conferido localmente
    assert qs[3]["state"] == "skipped" and "ilegível" in qs[3]["answer"]["text"]   # ilegível não é inventada
    assert qs[4]["answer"]["letter"] == "E" or qs[4]["answer"]["letter"] == "A"
    assert st["document_instructions"] == "Responda com atenção."
    # exporta nos 3 formatos; original intacto
    orig = storage.doc_path(st["id"]) / "original.txt"
    h0 = hashlib.sha256(orig.read_bytes()).hexdigest()
    r = cl.get(f"/api/docs/{st['id']}/export?format=txt")
    text = r.data.decode()
    assert r.status_code == 200 and ">>> RESPOSTA: Alternativa correta: B) Mercúrio" in text
    assert text.index("Qual é o planeta") < text.index("RESPOSTA: Alternativa correta: B") < text.index("2. Explique")
    assert cl.get(f"/api/docs/{st['id']}/export?format=docx").data[:2] == b"PK"
    assert cl.get(f"/api/docs/{st['id']}/export?format=pdf").data[:5] == b"%PDF-"
    assert hashlib.sha256(orig.read_bytes()).hexdigest() == h0


def test_docx_inplace_export_highlights_and_places(cl):
    import docx
    st = full_run(cl, "atividade.docx", sample_bytes("docx"))
    r = cl.get(f"/api/docs/{st['id']}/export?format=original")
    assert r.status_code == 200
    d = docx.Document(io.BytesIO(r.data))
    paras = d.paragraphs
    texts = [p.text for p in paras]
    i = next(i for i, t in enumerate(texts) if t.startswith("B) Mercúrio"))
    assert any(r.font.highlight_color for r in paras[i].runs)            # alternativa correta destacada
    assert any("Alternativa correta: B) Mercúrio" in t for t in texts[i:i + 4])
    assert any(t.startswith("2. Explique") for t in texts)               # estrutura original preservada
    assert not any(r.font.highlight_color for r in paras[texts.index("A) Vênus")].runs)


def test_pdf_inplace_export(cl):
    import pymupdf
    st = full_run(cl, "atividade.pdf", sample_bytes("pdf"))
    r = cl.get(f"/api/docs/{st['id']}/export?format=original")
    assert r.status_code == 200 and r.data[:5] == b"%PDF-"
    doc = pymupdf.open(stream=r.data, filetype="pdf")
    full = "\n".join(p.get_text() for p in doc)
    assert "Alternativa correta: B) Mercúrio" in full and "Qual é o planeta" in full or "Qual e o planeta" in full
    annots = [a for p in doc for a in (p.annots() or [])]
    assert annots, "esperava destaque da alternativa correta"


def test_image_flow_needs_vision_and_reports_it(cl, env, monkeypatch):
    from app import ocr
    monkeypatch.setattr(ocr, "available", lambda: False)      # sem leitor local instalado
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (400, 300), "white").save(buf, "PNG")
    d = upload(cl, "print.png", buf.getvalue())
    assert cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True}).status_code == 200
    st = wait(cl, d["id"])
    assert st["status"] == "error" and "nenhuma das IAs autorizadas lê imagens" in st["error"]       # erro claro, sem inventar
    config.update({"providers": {"local": {"vision": "yes"}}})
    assert cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True}).status_code == 200
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed"
    assert any(isinstance(m["content"], list) for c in env.calls for m in c["messages"])   # imagem foi enviada


def test_review_corrects_wrong_answer(cl, env):
    txt = "1. REVISAR esta questão?\nA) um\nB) dois (certa)\nC) tres\n"
    st = full_run(cl, "r.txt", txt.encode(), {"auto_review": True})
    a = st["questions"][0]["answer"]
    assert a["review"]["status"] == "corrigida" and a["letter"] == "A"


def test_math_mismatch_triggers_retry(cl, env):
    txt = "1. ERRO calcule 2 + 3 * 4\n"
    st = full_run(cl, "m.txt", txt.encode(), {"auto_review": False})
    v = st["questions"][0]["answer"]["verification"]
    assert v["status"] == "ok" and v.get("retried") and "14" in st["questions"][0]["answer"]["raw"]


def test_fallback_in_pipeline(cl, env, monkeypatch):
    from conftest import MockLLM
    import app.providers as P
    monkeypatch.setattr(P, "_sleep", lambda s: None)
    bad = MockLLM(); bad.mode = "500"
    config.update({"primary": "groq", "providers": {"groq": {"enabled": True, "api_key": "gsk_fakefakefakefake", "base_url": bad.url, "model": "x"}},
                   "fallback_order": ["local"]})
    d = upload(cl, "f.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed" and len(st["questions"]) == 5
    assert bad.calls and env.calls          # tentou a principal, caiu na reserva
    bad.srv.shutdown()


def test_consent_is_per_provider_chain(cl, env):
    d = upload(cl, "c.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True}); wait(cl, d["id"])
    n = len(env.calls)
    config.update({"providers": {"groq": {"enabled": True, "api_key": "gsk_fakefakefakefake"}}, "fallback_order": ["groq"]})
    r = cl.post(f"/api/docs/{d['id']}/answer", json={"prefs": {}})        # nova IA na cadeia → pede nova autorização
    assert r.status_code == 428 and len(env.calls) == n
    info = r.get_json()["need_consent"]
    assert {p["id"] for p in info["providers"]} == {"local", "groq"}


def test_pause_resume_cancel(cl, env):
    d = upload(cl, "p.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True}); wait(cl, d["id"])
    env.delay = 0.4
    cl.post(f"/api/docs/{d['id']}/answer", json={"prefs": {"auto_review": False}, "consent": True})
    time.sleep(0.5)
    assert cl.post(f"/api/docs/{d['id']}/pause", json={}).status_code == 200
    t0 = time.time()
    while time.time() - t0 < 5 and cl.get(f"/api/docs/{d['id']}").get_json()["status"] != "paused":
        time.sleep(0.1)
    s1 = cl.get(f"/api/docs/{d['id']}").get_json()
    assert s1["status"] == "paused"
    n1 = len(env.calls); time.sleep(1.2)
    assert len(env.calls) <= n1 + 1            # parou (no máximo a chamada em andamento termina)
    cl.post(f"/api/docs/{d['id']}/resume", json={})
    st = wait(cl, d["id"], timeout=30)
    assert st["status"] == "done"


def test_edit_redo_second_opinion_and_edit_survives_review(cl, env):
    st = full_run(cl, "e.txt", sample_bytes("txt"), {"auto_review": False})
    did = st["id"]
    r = cl.put(f"/api/docs/{did}/questions/q2", json={"answer_text": "Minha resposta manual"})
    q2 = next(q for q in r.get_json()["questions"] if q["id"] == "q2")
    assert q2["answer"]["edited"] and q2["answer"]["text"] == "Minha resposta manual"
    assert cl.post(f"/api/docs/{did}/review", json={"consent": True}).status_code == 200
    st = wait(cl, did)
    assert next(q for q in st["questions"] if q["id"] == "q2")["answer"]["text"] == "Minha resposta manual"
    # refazer com instrução específica
    assert cl.post(f"/api/docs/{did}/questions/q1/redo", json={"consent": True, "instruction": "responda em 1 linha"}).status_code == 200
    st = wait(cl, did)
    assert next(q for q in st["questions"] if q["id"] == "q1")["custom_instruction"] == "responda em 1 linha"
    assert any("responda em 1 linha" in str(m["content"]) for m in env.calls[-1]["messages"])
    # segunda análise
    assert cl.post(f"/api/docs/{did}/questions/q1/redo", json={"consent": True, "second_opinion": True}).status_code == 200
    st = wait(cl, did)
    assert next(q for q in st["questions"] if q["id"] == "q1")["answer"]["second_opinion"]["agree"] is True


def test_prefs_reach_the_prompt(cl, env):
    full_run(cl, "pf.txt", b"1. Explique a fotossintese.\n", {"length": "personalizada", "custom": "Responda como pirata", "lines": 3,
                                                               "language": "English", "register": "formal", "level": "superior", "step_by_step": True, "auto_review": False})
    system = env.calls[-1]["messages"][0]["content"]
    for frag in ("Responda como pirata", "NO MÁXIMO 3 linhas", "English", "formal", "Ensino Superior", "PREENCHA 'passos'"):
        assert frag in system, frag


def test_only_alternatives_mode(cl):
    st = full_run(cl, "oa.txt", sample_bytes("txt"), {"only_alternatives": True, "auto_review": False})
    assert st["questions"][0]["answer"]["text"] == "B) Mercúrio (certa)"


def test_delete_and_history(cl):
    d = upload(cl, "x.txt", SAMPLE.encode())
    assert len(cl.get("/api/docs").get_json()["docs"]) == 1
    assert cl.delete(f"/api/docs/{d['id']}").status_code == 200
    assert cl.get("/api/docs").get_json()["docs"] == []
    assert not (storage.docs_dir() / d["id"]).exists()
    upload(cl, "y.txt", SAMPLE.encode())
    assert cl.delete("/api/docs").get_json()["deleted"] == 1


def test_upload_validation(cl):
    r = cl.post("/api/docs", data={"file": (io.BytesIO(b"MZ fake"), "virus.pdf")}, content_type="multipart/form-data")
    assert r.status_code == 422
    r = cl.post("/api/docs", data={"file": (io.BytesIO(b"x"), "a.exe")}, content_type="multipart/form-data")
    assert r.status_code == 422 and "Formato" in r.get_json()["error"]
    r = cl.post("/api/docs", data={"file": (io.BytesIO(b""), "a.txt")}, content_type="multipart/form-data")
    assert r.status_code == 422


def test_security_headers_and_guards(cl):
    assert cl.get("/api/settings", headers={"Host": "evil.com"}).status_code == 403          # DNS rebinding
    assert cl.post("/api/docs", json={}, headers={"Origin": "http://evil.com"}).status_code == 403   # CSRF
    assert cl.get("/api/docs/../../etc/passwd").status_code in (404, 308)
    assert cl.get("/api/docs/zzzzzzzzzzzz").status_code == 404
    assert cl.get("/api/docs/ABCDEF123456/file").status_code == 404
    r = cl.get("/")
    assert r.status_code == 200 and "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_settings_api_hides_keys(cl):
    r = cl.put("/api/settings", json={"providers": {"groq": {"api_key": "gsk_TOPSECRETVALUE123456", "enabled": True}}, "allow_paid": True})
    assert "TOPSECRET" not in r.get_data(as_text=True)
    assert "TOPSECRET" not in cl.get("/api/settings").get_data(as_text=True)
    assert cl.get("/api/settings").get_json()["providers"]["groq"]["has_key"] is True
    assert cl.get("/api/settings/models/local").get_json()["models"] == ["gemini-9-flash-image", "mock-model", "mock-vision", "orpheus-tts"]
    assert cl.post("/api/settings/test/local", json={}).get_json()["ok"] is True


def test_paid_test_is_blocked_by_default(cl):
    cl.put("/api/settings", json={"providers": {"claude": {"api_key": "sk-ant-fakefakefakefake", "enabled": True}}})
    r = cl.post("/api/settings/test/claude", json={})
    assert r.status_code == 402 and "PAGO" in r.get_json()["error"]


def test_recover_after_restart(cl):
    d = upload(cl, "z.txt", SAMPLE.encode())
    from app import docs
    docs.mutate(d["id"], lambda s: s.update(status="answering"))
    docs.recover()
    assert cl.get(f"/api/docs/{d['id']}").get_json()["status"] == "uploaded"


def test_wrong_model_is_auto_fixed(cl, env):
    from app import providers
    cl.put("/api/settings", json={"providers": {"local": {"model": "modelo-velho"}}})
    r = cl.post("/api/settings/test/local", json={})
    assert r.status_code == 200 and "troquei automaticamente" in r.get_json()["reply"]
    assert config.load()["providers"]["local"]["model"] in ("mock-model", "mock-vision")       # nunca image/tts
    # também durante o uso normal
    cl.put("/api/settings", json={"providers": {"local": {"model": "modelo-velho"}}})
    d = upload(cl, "m.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    assert wait(cl, d["id"])["status"] == "analyzed"


def test_pick_model_prefers_text_models():
    from app import providers
    ids = ["models/gemini-3.8-flash-image", "models/gemini-3.8-flash", "models/gemini-3.8-flash-lite", "gemini-3.8-pro", "gemini-tts"]
    assert providers.pick_model("gemini", ids, "x") == "models/gemini-3.8-flash"
    g = ["whisper-large-v3", "openai/gpt-oss-120b", "openai/gpt-oss-safeguard-20b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    assert providers.pick_model("groq", g) == "openai/gpt-oss-120b"
    assert providers.pick_model("openrouter", ["a/b", "x/llama:free"]) == "x/llama:free"


def test_overloaded_model_falls_back_to_other_model_same_provider(cl, env, monkeypatch):
    from app import providers
    monkeypatch.setattr(providers, "_sleep", lambda s: None)
    env.fail_models = {"mock-model"}                       # 503 "alta demanda" só neste modelo
    r = providers.Router(allowed=["local"])
    assert r.complete("RESOLVEDOR", "oi") and r.last_model == "mock-vision" and r.last_provider == "local"
    assert config.load()["providers"]["local"]["model"] == "mock-model"      # configuração do usuário NÃO é alterada


def test_batch_mode_uses_far_fewer_calls(cl, env):
    st = full_run(cl, "lote.txt", sample_bytes("txt"), {"batch": True, "auto_review": False})
    assert st["status"] == "done"
    assert len(env.calls) == 2                      # 1 identificação + 1 lote (antes: 1 + 4 chamadas)
    qs = st["questions"]
    assert qs[0]["answer"]["letter"] == "B" and qs[4]["answer"]["letter"] == "A"
    assert qs[2]["answer"]["verification"]["status"] == "ok"
    assert qs[3]["state"] == "skipped" and not any("q4" in str(c) for c in env.calls[1:])   # ilegível nem é enviada
    assert "LOTE" in env.calls[1]["messages"][0]["content"]


def test_batch_missing_items_are_redone_individually(cl, env):
    env.batch_drop = {"q2"}
    st = full_run(cl, "lote2.txt", sample_bytes("txt"), {"batch": True, "auto_review": False})
    assert all(q["state"] in ("done", "skipped") for q in st["questions"])
    assert st["questions"][1]["answer"]["text"]                    # q2 foi refeita sozinha
    assert len(env.calls) == 3                                      # identificação + lote + 1 individual


def test_batch_math_mismatch_is_retried_individually(cl, env):
    txt = "1. ERRO calcule 2 + 3 * 4\n2. Explique a gravidade.\n"
    st = full_run(cl, "lote3.txt", txt.encode(), {"batch": True, "auto_review": False})
    v = st["questions"][0]["answer"]["verification"]
    assert v["status"] == "ok" and "14" in st["questions"][0]["answer"]["raw"]


def test_batch_smaller_when_long_answers():
    from app import solver
    qs = [{"statement": "x" * 50, "context": "", "alternatives": []} for _ in range(12)]
    short = solver.plan_batches(qs, solver.merge_prefs({"batch": True, "batch_size": 8}))
    longa = solver.plan_batches(qs, solver.merge_prefs({"batch": True, "batch_size": 8, "length": "longa"}))
    assert [len(b) for b in short] == [8, 4] and max(len(b) for b in longa) == 3


def _quiz_png():
    from PIL import Image, ImageDraw, ImageFont
    f = ImageFont.truetype("/home/user/automatic-working/app/fonts/DejaVuSans.ttf", 24)
    im = Image.new("RGB", (900, 260), "white"); d = ImageDraw.Draw(im)
    for i, l in enumerate(["1. Qual e o planeta mais proximo do Sol?", "A) Venus", "B) Mercurio (certa)", "C) Terra"]):
        d.text((30, 20 + i * 50), l, fill="black", font=f)
    buf = io.BytesIO(); im.save(buf, "PNG")
    return buf.getvalue()


def test_ocr_bridge_lets_text_only_ai_solve_images(cl, env, monkeypatch):
    """IA que só lê texto + imagem: o OCR local converte em texto e a IA responde (nenhuma imagem é enviada)."""
    from app import ocr
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_image", lambda p: "1. Qual e o planeta mais proximo do Sol?\nA) Venus\nB) Mercurio (certa)\nC) Terra")
    d = upload(cl, "print.png", _quiz_png())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed" and len(st["questions"]) == 1
    assert not any(isinstance(m["content"], list) for c in env.calls for m in c["messages"])      # nada de imagem enviada
    assert "OCR" in env.calls[0]["messages"][1]["content"]                                        # a IA é avisada
    cl.post(f"/api/docs/{d['id']}/answer", json={"prefs": {"auto_review": False}, "consent": True})
    st = wait(cl, d["id"])
    assert st["questions"][0]["answer"]["letter"] == "B"


def test_ocr_fallback_when_vision_ai_fails(cl, env, monkeypatch):
    """IA com visão cai (503): em vez de falhar, usa OCR e as outras IAs de texto assumem."""
    from app import ocr
    from conftest import MockLLM
    import app.providers as P
    monkeypatch.setattr(P, "_sleep", lambda s: None)
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "ocr_image", lambda p: "1. Qual e o planeta mais proximo do Sol?\nA) Venus\nB) Mercurio (certa)")
    bad = MockLLM(); bad.mode = "503"
    config.update({"primary": "groq", "providers": {"groq": {"enabled": True, "api_key": "gsk_fakefakefakefake", "base_url": bad.url,
                   "model": "gemini-vision", "vision": "yes"}, "local": {"vision": "no"}}, "fallback_order": ["local"]})
    d = upload(cl, "p2.png", _quiz_png())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed" and len(st["questions"]) == 1
    bad.srv.shutdown()


def test_real_ocr_reads_portuguese_screenshot():
    pytest = __import__("pytest")
    pytest.importorskip("rapidocr_onnxruntime")
    import tempfile, pathlib
    from app import ocr
    p = pathlib.Path(tempfile.mkdtemp()) / "q.png"
    p.write_bytes(_quiz_png())
    txt = ocr.ocr_image(p).lower()
    assert "planeta" in txt and "mercurio" in txt and "b)" in txt.replace(" ", "")


def test_auto_mode_identifies_and_answers_by_itself(cl, env):
    d = upload(cl, "auto.txt", SAMPLE.encode())
    r = cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True, "auto": True, "prefs": {"auto_review": False}})
    assert r.status_code == 200
    st = wait(cl, d["id"], states=("done", "error"))                    # um único clique: chega direto em "respondido"
    assert st["status"] == "done" and st["questions"][0]["answer"]["letter"] == "B"


def test_auto_consent_is_opt_in(cl, env):
    d = upload(cl, "ac.txt", SAMPLE.encode())
    assert cl.post(f"/api/docs/{d['id']}/analyze", json={}).status_code == 428          # padrão: pergunta sempre
    cl.put("/api/settings", json={"auto_consent": True})
    assert cl.post(f"/api/docs/{d['id']}/analyze", json={"auto": True, "prefs": {"auto_review": False}}).status_code == 200
    assert wait(cl, d["id"], states=("done", "error"))["status"] == "done"
    assert wait(cl, d["id"])["status"] == "done"


def test_empty_ai_response_is_retried_with_more_tokens(cl, env):
    env.empty_first = 1                                      # modelo de raciocínio "gastou tudo pensando": vazio
    d = upload(cl, "vazio.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed" and len(st["questions"]) == 5
    assert env.calls[1]["max_tokens"] == 2 * env.calls[0]["max_tokens"]


def test_truncated_json_is_salvaged(cl, env):
    env.truncate_extract = True                              # resposta cortada no meio
    d = upload(cl, "cortado.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "analyzed" and len(st["questions"]) >= 3        # aproveitou as completas


def test_invalid_format_error_explains_why(cl, env):
    env.empty_first = 5
    d = upload(cl, "vazio2.txt", SAMPLE.encode())
    cl.post(f"/api/docs/{d['id']}/analyze", json={"consent": True})
    st = wait(cl, d["id"])
    assert st["status"] == "error" and "resposta vazia" in st["error"] and "Configurações" in st["error"]


def test_groq_gpt_oss_gets_low_reasoning(monkeypatch):
    from app import providers
    seen = {}

    class R:
        status_code = 200
        headers = {}
        text = ""
        def json(self): return {"choices": [{"message": {"content": "ok"}}]}
    monkeypatch.setattr(providers.requests, "post", lambda url, headers=None, json=None, timeout=None: seen.update(p=json) or R())
    cfg = {"api_key": "gsk_x" * 5, "model": "openai/gpt-oss-120b", "base_url": "https://api.groq.com/openai/v1", "vision": "auto"}
    providers.call_provider("groq", cfg, "s", "u")
    assert seen["p"]["reasoning_effort"] == "low"
