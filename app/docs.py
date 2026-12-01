"""Serviço de documentos: upload, análise, resolução, revisão, pausa e refação."""
import contextvars
import threading
import time
from pathlib import Path

from . import config, extract, questions, solver, storage
from .providers import AllProvidersFailed, Router, supports_vision

_locks = {}
_locks_guard = threading.Lock()
_active = {}     # doc_id -> {"thread","pause","cancel"}


class Busy(Exception):
    pass


class NeedConsent(Exception):
    def __init__(self, info):
        self.info = info


def _lock(doc_id):
    with _locks_guard:
        return _locks.setdefault(doc_id, threading.RLock())


def _state_path(doc_id):
    return storage.doc_path(doc_id) / "state.json"


def load(doc_id):
    st = storage.read_json(_state_path(doc_id))
    if st is None:
        raise KeyError(doc_id)
    return st


def content(doc_id):
    return storage.read_json(storage.doc_path(doc_id) / "content.json", {"pages": []})


def mutate(doc_id, fn):
    with _lock(doc_id):
        st = load(doc_id)
        r = fn(st)
        st["updated"] = time.time()
        storage.write_json(_state_path(doc_id), st)
        return r if r is not None else st


def public(st):
    d = dict(st)
    d["busy"] = is_busy(st["id"])
    return d


def is_busy(doc_id):
    a = _active.get(doc_id)
    return bool(a and a["thread"].is_alive())


def list_docs():
    out = []
    for p in sorted(storage.docs_dir().iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_dir() and storage.valid_id(p.name):
            st = storage.read_json(p / "state.json")
            if st:
                qs = st.get("questions", [])
                out.append({"id": st["id"], "name": st["name"], "kind": st["kind"], "status": st["status"],
                            "created": st["created"], "updated": st.get("updated"),
                            "total": len(qs), "done": sum(1 for q in qs if q["state"] in ("done", "skipped"))})
    return out


def recover():
    """Ao iniciar o programa: tarefas que estavam rodando foram interrompidas (todos os usuários)."""
    for uid in storage.all_user_ids():
        tok = storage.set_user(uid) if uid else None
        try:
            _recover_current()
        finally:
            if tok is not None:
                storage.reset_user(tok)


def _recover_current():
    for p in storage.docs_dir().iterdir():
        if p.is_dir() and storage.valid_id(p.name):
            def fix(st):
                if st["status"] in ("analyzing", "answering", "reviewing", "paused", "working"):
                    st["status"] = "analyzed" if st.get("questions") else "uploaded"
                    st["progress"] = {"phase": "", "done": 0, "total": 0, "message": "Processamento interrompido (programa foi reiniciado)."}
                for q in st.get("questions", []):
                    if q["state"] == "working":
                        q["state"] = "pending"
            try:
                mutate(p.name, fix)
            except Exception:
                pass


# ------------------------------------------------------------------ upload
def create(filename: str, data: bytes) -> dict:
    ext = Path(filename).suffix.lower()
    if ext not in extract.ALLOWED:
        raise extract.ExtractError("Formato não aceito. Envie PDF, DOCX, TXT, PNG ou JPG.")
    if not data:
        raise extract.ExtractError("O arquivo está vazio.")
    if len(data) > extract.MAX_BYTES:
        raise extract.ExtractError("Arquivo grande demais (máximo 60 MB).")
    if not extract.sniff(data, ext):
        raise extract.ExtractError("O conteúdo do arquivo não corresponde ao formato informado.")
    doc_id = storage.new_id()
    d = storage.doc_path(doc_id)
    d.mkdir(parents=True)
    try:
        orig = d / f"original{ext}"
        orig.write_bytes(data)
        storage.secure_file(orig)
        kind = extract.ALLOWED[ext]
        res = extract.extract(orig, kind, d)
    except Exception:
        storage.delete_doc(doc_id)
        raise
    storage.write_json(d / "content.json", {"pages": res["pages"]})
    safe_name = Path(filename).name[:150] or f"documento{ext}"
    st = {
        "id": doc_id, "name": safe_name, "ext": ext, "kind": kind, "size": len(data),
        "created": time.time(), "updated": time.time(), "status": "uploaded",
        "pages": [{"n": p["n"], "scanned": p.get("scanned", False), "has_image": bool(p.get("image"))} for p in res["pages"]],
        "virtual_pages": bool(res.get("virtual_pages")),
        "consent": None, "document_instructions": "", "questions": [], "prefs": solver.merge_prefs({}),
        "progress": {"phase": "", "done": 0, "total": 0, "message": ""}, "error": "", "calls_used": 0, "log": [],
    }
    storage.write_json(d / "state.json", st)
    return st


# ------------------------------------------------------------------ consentimento
def consent_info(doc_id):
    st = load(doc_id)
    cfg = config.load()
    chain = config.provider_chain(cfg)
    provs = []
    for pid in chain:
        p = cfg["providers"][pid]
        cat = config.CATALOG[pid]
        paid = config.is_paid(pid, p)
        provs.append({"id": pid, "label": cat["label"], "model": p["model"], "cost": cat["cost"], "paid": paid,
                      "blocked": paid and not cfg["allow_paid"], "local": pid == "local",
                      "vision": supports_vision(pid, p)})
    n = len(st["questions"]) or max(1, len(st["pages"]) * 3)
    chunks = len(questions.build_chunks(content(doc_id)["pages"], True)) if not st["questions"] else 0
    calls = max(1, -(-n // st["prefs"].get("batch_size", 6))) if st["prefs"].get("batch") else n
    est = chunks + calls + (max(1, n // 4) if st["prefs"].get("auto_review") else 0)
    sends_images = any(pg["has_image"] for pg in st["pages"])
    return {"providers": provs, "estimate_requests": est, "sends_images": sends_images,
            "doc": st["name"], "pages": len(st["pages"]), "any_paid": any(p["paid"] for p in provs),
            "limits": cfg["limits"], "allow_paid": cfg["allow_paid"]}


def ensure_consent(doc_id, consent_flag: bool):
    st = load(doc_id)
    cfg = config.load()
    chain = config.provider_chain(cfg)
    have = (st.get("consent") or {}).get("providers", [])
    if all(p in have for p in chain) and chain:
        return have
    if consent_flag or (chain and cfg.get("auto_consent")):
        mutate(doc_id, lambda s: s.__setitem__("consent", {"providers": chain, "ts": time.time(), "auto": not consent_flag}))
        return chain
    raise NeedConsent(consent_info(doc_id))


# ------------------------------------------------------------------ infraestrutura de tarefas
def _start(doc_id, target, *args):
    if is_busy(doc_id):
        raise Busy("Este documento já está sendo processado.")
    ctl = {"pause": threading.Event(), "cancel": False}

    def runner():
        try:
            target(doc_id, ctl, *args)
        except Exception as e:  # nunca deixa a thread morrer sem avisar
            def fail(st):
                st["status"] = "error"
                st["error"] = f"Erro inesperado: {type(e).__name__}: {e}"
            try:
                mutate(doc_id, fail)
            except Exception:
                pass
    ctx = contextvars.copy_context()          # a tarefa herda o usuário da requisição
    t = threading.Thread(target=lambda: ctx.run(runner), daemon=True)
    _active[doc_id] = {"thread": t, **ctl}
    t.start()


def _wait_pause(doc_id, ctl, phase_status):
    if ctl["pause"].is_set():
        mutate(doc_id, lambda s: s.__setitem__("status", "paused"))
        while ctl["pause"].is_set() and not ctl["cancel"]:
            time.sleep(0.15)
        if not ctl["cancel"]:
            mutate(doc_id, lambda s: s.__setitem__("status", phase_status))


def _progress(doc_id, phase, done, total, msg=""):
    mutate(doc_id, lambda s: s.__setitem__("progress", {"phase": phase, "done": done, "total": total, "message": msg}))


def _router(doc_id):
    st = load(doc_id)
    budget = {"used": st.get("calls_used", 0)}
    return Router(allowed=(st.get("consent") or {}).get("providers", []), budget=budget), budget


def _save_budget(doc_id, budget):
    mutate(doc_id, lambda s: s.__setitem__("calls_used", budget["used"]))


def _fmt_err(e):
    if isinstance(e, AllProvidersFailed):
        return "Nenhuma IA conseguiu responder → " + str(e)
    return str(e)


# ------------------------------------------------------------------ análise (identificar questões)
def start_analyze(doc_id, consent: bool, local: bool = False, auto_prefs=None):
    """auto_prefs != None → modo automático: depois de identificar, já responde tudo."""
    if is_busy(doc_id):
        raise Busy("Este documento já está sendo processado.")
    if not local:
        ensure_consent(doc_id, consent)
    elif auto_prefs is not None:
        auto_prefs = None        # sem IA não há o que responder automaticamente
    _start(doc_id, _run_analyze, local, auto_prefs)


def _run_analyze(doc_id, ctl, local, auto_prefs=None):
    pages = content(doc_id)["pages"]
    workdir = storage.doc_path(doc_id)
    mutate(doc_id, lambda s: s.update(status="analyzing", error="", questions=[],
                                      progress={"phase": "analyze", "done": 0, "total": 1, "message": "Identificando questões…"}))
    try:
        if local:
            qs = questions.detect_local(pages)
            instr = ""
        else:
            router, budget = _router(doc_id)
            cfg = config.load()
            vision_ok = any(supports_vision(p, cfg["providers"][p]) for p in router.allowed if p in cfg["providers"])
            instr, qs = questions.identify(
                router, pages, workdir, vision_ok,
                progress=lambda i, n: _progress(doc_id, "analyze", i, n, f"Lendo trecho {i + 1} de {n}…"),
                should_stop=lambda: ctl["cancel"])
            _save_budget(doc_id, budget)
    except (AllProvidersFailed, ValueError) as e:
        mutate(doc_id, lambda s: s.update(status="error", error=_fmt_err(e)))
        return
    if ctl["cancel"]:
        mutate(doc_id, lambda s: s.update(status="uploaded", progress={"phase": "", "done": 0, "total": 0, "message": "Cancelado."}))
        return

    def done(s):
        s["questions"], s["document_instructions"], s["status"] = qs, instr, "analyzed"
        s["analysis_mode"] = "local" if local else "ai"
        msg = f"{len(qs)} questão(ões) identificada(s)." if qs else "Nenhuma questão foi encontrada neste documento."
        s["progress"] = {"phase": "analyze", "done": 1, "total": 1, "message": msg}
    mutate(doc_id, done)
    if auto_prefs is not None and qs and not ctl["cancel"]:
        mutate(doc_id, lambda s: s.__setitem__("prefs", solver.merge_prefs(auto_prefs)))
        _run_answer(doc_id, ctl, None)          # modo automático: segue direto para as respostas


# ------------------------------------------------------------------ resolver
def start_answer(doc_id, prefs, consent: bool, only=None):
    if is_busy(doc_id):
        raise Busy("Este documento já está sendo processado.")
    ensure_consent(doc_id, consent)
    p = solver.merge_prefs(prefs)
    st = load(doc_id)
    if not st["questions"]:
        raise ValueError("Nenhuma questão identificada ainda. Clique em 'Identificar questões' primeiro.")
    mutate(doc_id, lambda s: s.__setitem__("prefs", p))
    _start(doc_id, _run_answer, only)


def _ctx(doc_id):
    st = load(doc_id)
    return {"doc_instr": st.get("document_instructions", ""), "prefs": st["prefs"],
            "pages": content(doc_id)["pages"], "workdir": storage.doc_path(doc_id)}


def _skipped_answer(q):
    why = "incompleta" if q["status"] == "incompleta" else "ilegível"
    note = f" ({q['note']})" if q.get("note") else ""
    return {"text": f"[Questão {why}{note}: não foi respondida automaticamente. "
                    f"Edite o enunciado e use 'Refazer questão' para tentar mesmo assim.]",
            "letter": None, "confidence": 0.0, "doubt": "", "provider": None, "model": None,
            "edited": False, "review": None, "second_opinion": None, "skipped": True, "verification": {"status": "nao_verificavel"}}


def _run_answer(doc_id, ctl, only):
    router, budget = _router(doc_id)
    ctx = _ctx(doc_id)
    st = load(doc_id)
    ids = [q["id"] for q in st["questions"]
           if (q["id"] in only if only else q["state"] in ("pending", "error", "working"))]
    total = len(ids)
    mutate(doc_id, lambda s: s.update(status="answering", error="",
                                      progress={"phase": "answer", "done": 0, "total": total, "message": "Respondendo…"}))
    consecutive_fail = 0
    prefs = solver.merge_prefs(ctx["prefs"])
    # questões incompletas/ilegíveis nunca vão para a IA (a menos que o usuário peça "refazer")
    if not only:
        for qid in [i for i in ids if next(x for x in load(doc_id)["questions"] if x["id"] == i)["status"] != "ok"]:
            q = next(x for x in load(doc_id)["questions"] if x["id"] == qid)
            ans = _skipped_answer(q)
            mutate(doc_id, lambda s, qid=qid, ans=ans: _set_q(s, qid, state="skipped", answer=ans, error=""))
        ids = [i for i in ids if next(x for x in load(doc_id)["questions"] if x["id"] == i)["status"] == "ok"]
    qmap = {x["id"]: x for x in load(doc_id)["questions"]}
    todo = [qmap[i] for i in ids if not (qmap[i].get("answer") and qmap[i]["answer"].get("edited") and not only)]
    groups = solver.plan_batches(todo, prefs) if prefs["batch"] else [[q] for q in todo]
    done_n = total - len(todo)
    for group in groups:
        _wait_pause(doc_id, ctl, "answering")
        if ctl["cancel"]:
            break
        label = f"Questão {group[0]['number']}" if len(group) == 1 else f"Questões {group[0]['number']} a {group[-1]['number']}"
        _progress(doc_id, "answer", done_n, total, label + "…")
        for q in group:
            mutate(doc_id, lambda s, qid=q["id"]: _set_q(s, qid, state="working"))
        try:
            results = solver.solve_batch(router, group, ctx) if len(group) > 1 else {group[0]["id"]: solver.solve(router, group[0], ctx)}
            consecutive_fail = 0
            for q in group:
                mutate(doc_id, lambda s, qid=q["id"]: _set_q(s, qid, state="done", answer=results[qid], error=""))
            done_n += len(group)
        except (AllProvidersFailed, ValueError) as e:
            consecutive_fail += 1
            msg = _fmt_err(e)
            for q in group:
                mutate(doc_id, lambda s, qid=q["id"]: _set_q(s, qid, state="error", error=msg))
            if consecutive_fail >= 3 or _fatal(e):
                _save_budget(doc_id, budget)
                mutate(doc_id, lambda s: s.update(status="error", error="Processamento interrompido: " + msg))
                return
    _save_budget(doc_id, budget)
    if ctl["cancel"]:
        mutate(doc_id, lambda s: s.update(status="analyzed", progress={"phase": "", "done": 0, "total": 0, "message": "Cancelado."}))
        return
    mutate(doc_id, lambda s: s["progress"].update(done=total, message="Respostas prontas."))
    if ctx["prefs"].get("auto_review"):
        _run_review(doc_id, ctl, router, budget)
    else:
        mutate(doc_id, lambda s: s.update(status="done"))


def _fatal(e):
    """Erros que não adianta repetir nas próximas questões."""
    if isinstance(e, AllProvidersFailed) and e.failures:
        return all(k in ("limit", "config", "paid", "auth", "quota") for _, k, _ in e.failures)
    return False


def _set_q(s, qid, **kw):
    for q in s["questions"]:
        if q["id"] == qid:
            if q.get("answer") and q["answer"].get("edited") and "answer" in kw and kw["answer"] and not kw["answer"].get("edited") and kw.get("_force") is None:
                kw.pop("answer")      # o usuário editou durante o processamento: preserva
            kw.pop("_force", None)
            q.update(kw)
            return


# ------------------------------------------------------------------ revisão
def start_review(doc_id, consent: bool):
    if is_busy(doc_id):
        raise Busy("Este documento já está sendo processado.")
    ensure_consent(doc_id, consent)
    if not any(q.get("answer") for q in load(doc_id)["questions"]):
        raise ValueError("Ainda não há respostas para revisar.")

    def target(doc_id, ctl):
        router, budget = _router(doc_id)
        _run_review(doc_id, ctl, router, budget)
    _start(doc_id, target)


def _run_review(doc_id, ctl, router, budget):
    mutate(doc_id, lambda s: s.update(status="reviewing", progress={"phase": "review", "done": 0, "total": 1, "message": "Revisando respostas…"}))
    ctx = _ctx(doc_id)
    st = load(doc_id)
    qs = st["questions"]
    try:
        changed = solver.review(router, qs, ctx, should_stop=lambda: ctl["cancel"],
                                progress=lambda i, n: (_wait_pause(doc_id, ctl, "reviewing"),
                                                       _progress(doc_id, "review", i, n, "Revisando respostas…")))
    except Exception as e:
        mutate(doc_id, lambda s: s.update(status="done", progress={"phase": "review", "done": 1, "total": 1, "message": "Revisão falhou: " + _fmt_err(e)}))
        _save_budget(doc_id, budget)
        return

    def apply(s):
        by = {q["id"]: q for q in qs}
        for q in s["questions"]:
            nq = by.get(q["id"])
            if nq and nq.get("answer") and not (q.get("answer") or {}).get("edited"):
                q["answer"] = nq["answer"]
        s["status"] = "done"
        s["progress"] = {"phase": "review", "done": 1, "total": 1,
                         "message": f"Revisão concluída. {changed} resposta(s) corrigida(s)." if changed else "Revisão concluída. Nenhuma correção necessária."}
    mutate(doc_id, apply)
    _save_budget(doc_id, budget)


# ------------------------------------------------------------------ refazer / segunda análise
def start_redo(doc_id, qid, instruction, second: bool, consent: bool):
    if is_busy(doc_id):
        raise Busy("Este documento já está sendo processado.")
    ensure_consent(doc_id, consent)
    st = load(doc_id)
    if not any(q["id"] == qid for q in st["questions"]):
        raise KeyError(qid)
    if second and not any(q["id"] == qid and q.get("answer") and not q["answer"].get("skipped") for q in st["questions"]):
        raise ValueError("Responda a questão antes de pedir uma segunda análise.")

    def target(doc_id, ctl):
        router, budget = _router(doc_id)
        ctx = _ctx(doc_id)
        if instruction is not None and not second:
            mutate(doc_id, lambda s: _set_q(s, qid, custom_instruction=instruction.strip()[:1000]))
        q = next(x for x in load(doc_id)["questions"] if x["id"] == qid)
        prev_status = load(doc_id)["status"]
        mutate(doc_id, lambda s: (s.update(status="answering", progress={"phase": "redo", "done": 0, "total": 1, "message": f"Refazendo questão {q['number']}…"}),
                                  _set_q(s, qid, state="working")))
        try:
            if second:
                ans = solver.second_opinion(router, q, ctx)
            else:
                ans = solver.solve(router, q, ctx)
            mutate(doc_id, lambda s: _set_q(s, qid, state="done", answer=ans, error="", _force=True))
        except (AllProvidersFailed, ValueError) as e:
            msg = _fmt_err(e)
            restore = "done" if q.get("answer") else "error"
            mutate(doc_id, lambda s: _set_q(s, qid, state=restore, error=msg))
        _save_budget(doc_id, budget)
        mutate(doc_id, lambda s: s.update(status="done" if any(x.get("answer") for x in s["questions"]) else "analyzed",
                                          progress={"phase": "redo", "done": 1, "total": 1, "message": "Questão atualizada."}))
    _start(doc_id, target)


# ------------------------------------------------------------------ edição manual
def edit_question(doc_id, qid, patch: dict):
    def fn(s):
        for q in s["questions"]:
            if q["id"] != qid:
                continue
            for f in ("statement", "context", "custom_instruction", "number", "type"):
                if f in patch and isinstance(patch[f], str):
                    q[f] = patch[f].strip()[:20000]
                    if f == "statement" and q["status"] != "ok":
                        q["status"] = "ok"
            if isinstance(patch.get("alternatives"), list):
                q["alternatives"] = [{"letter": str(a.get("letter", ""))[:3], "text": str(a.get("text", ""))[:2000]}
                                     for a in patch["alternatives"] if isinstance(a, dict)]
            if "answer_text" in patch and isinstance(patch["answer_text"], str):
                a = q.get("answer") or {"letter": None, "confidence": 1.0, "doubt": "", "provider": None, "model": None,
                                        "review": None, "second_opinion": None, "verification": {"status": "nao_verificavel"}}
                a["text"] = patch["answer_text"].strip()[:30000]
                a["edited"] = True
                a["doubt"] = ""
                if "letter" in patch:
                    a["letter"] = (str(patch["letter"]).strip().upper()[:12] or None)
                q["answer"], q["state"] = a, "done"
            return
        raise KeyError(qid)
    return mutate(doc_id, fn)


def control(doc_id, action):
    a = _active.get(doc_id)
    if not a or not a["thread"].is_alive():
        raise Busy("Nenhum processamento em andamento.")
    if action == "pause":
        a["pause"].set()
    elif action == "resume":
        a["pause"].clear()
    elif action == "cancel":
        a["cancel"] = True
        a["pause"].clear()
