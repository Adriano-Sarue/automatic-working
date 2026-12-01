"""Resolução, verificação, revisão e segunda análise das questões."""
import re

from . import mathcheck
from .providers import AllProvidersFailed
from .questions import ask_json

DEFAULT_PREFS = {
    "length": "media",            # curta | media | longa | personalizada
    "custom": "",                 # instruções do usuário (usadas em "personalizada" e como extra)
    "register": "natural",        # natural | formal
    "only_alternatives": False,
    "step_by_step": False,
    "explanations": True,
    "level": "medio",             # fundamental1 | fundamental2 | medio | superior | posgraduacao
    "lines": 0,                   # 0 = sem limite definido
    "detail": 3,                  # 1..5
    "writing_style": "neutro",    # neutro | didatico | objetivo | academico | descontraido
    "language": "Português do Brasil",
    "auto_review": True,
    "batch": False,               # modo econômico: várias questões por chamada
    "batch_size": 6,
}

LEVELS = {
    "fundamental1": "Ensino Fundamental I (crianças de 6 a 10 anos): frases curtas e vocabulário bem simples",
    "fundamental2": "Ensino Fundamental II (11 a 14 anos): vocabulário simples e exemplos do dia a dia",
    "medio": "Ensino Médio (15 a 18 anos)",
    "superior": "Ensino Superior (graduação)",
    "posgraduacao": "Pós-graduação: rigor técnico e terminologia especializada",
}
STYLES = {
    "neutro": "estilo neutro e claro",
    "didatico": "estilo didático, como um professor explicando",
    "objetivo": "estilo objetivo, sem rodeios",
    "academico": "estilo acadêmico, com terminologia adequada",
    "descontraido": "estilo leve e descontraído, mas correto",
}
LENGTHS = {
    "curta": "RESPOSTA CURTA: direta e resumida, no máximo 1 ou 2 frases.",
    "media": "RESPOSTA MÉDIA: com explicação básica, em um parágrafo de 3 a 5 linhas.",
    "longa": "RESPOSTA LONGA: detalhada e completa, em vários parágrafos, com fundamentação e exemplos quando úteis.",
}
DETAIL = {1: "mínimo de detalhes", 2: "poucos detalhes", 3: "nível de detalhe equilibrado",
          4: "bastante detalhe", 5: "máximo de detalhe e aprofundamento"}

SYS_SOLVE = """RESOLVEDOR
Você é um professor especialista que resolve questões de provas e atividades com MÁXIMA PRECISÃO.
Responda SOMENTE com um JSON válido neste formato:
{"resposta": "a resposta final em texto",
 "alternativa": "letra escolhida (ex.: C) ou sequência para V/F (ex.: V-F-V) ou null se não houver alternativas",
 "explicacao": "justificativa",
 "passos": ["passo 1", "passo 2"],
 "verificacao": {"expressao": "expressão numérica que calcula o resultado final, ou null", "resultado": "número final, ou null"},
 "confianca": 0.0,
 "duvida": "o que está incerto/incompleto/ambíguo, ou null"}
Regras obrigatórias:
- Use o conteúdo do documento (enunciado, contexto, figuras) como fonte principal.
- Em questões objetivas, analise TODAS as alternativas antes de escolher e escolha apenas as que estão corretas.
- NUNCA invente dados, fontes, citações ou números. Se faltar informação, diga em 'duvida' e reduza 'confianca'.
- 'confianca' vai de 0 a 1 (use menos de 0.6 quando houver dúvida real).
- Matemática em texto simples/unicode (x², √, ½, ≤). NÃO use LaTeX nem símbolos $ ou \\.
- Em cálculos, resolva com cuidado e preencha 'verificacao' com uma expressão que use apenas números, + - * / ** ( ), sqrt(), pi, sin(), cos(), tan(), log() — ela será conferida por um programa.
- Respeite fielmente as preferências de formato abaixo."""

SYS_REVIEW = """REVISOR
Você é um revisor rigoroso. Para cada questão e resposta recebidas, resolva você mesmo de forma independente e compare.
Responda SOMENTE com JSON: {"revisoes": [{"id": "q1", "situacao": "ok|corrigir|duvida", "alternativa_correta": "letra ou null", "observacao": "motivo curto"}]}
- 'ok': a resposta está correta. 'corrigir': está errada (explique em 'observacao'). 'duvida': não é possível afirmar com segurança.
- Não invente informações; se o enunciado estiver incompleto, use 'duvida'."""

_FIG_WORDS = re.compile(r"figura|gr[áa]fico|imagem|tabela|mapa|charge|tirinha|ilustra|diagrama|esquema|foto|quadro|abaixo|acima|observe", re.I)


def merge_prefs(p):
    out = dict(DEFAULT_PREFS)
    for k, v in (p or {}).items():
        if k in out:
            out[k] = v
    try:
        out["detail"] = min(5, max(1, int(out["detail"])))
        out["lines"] = max(0, int(out["lines"] or 0))
    except (TypeError, ValueError):
        out["detail"], out["lines"] = 3, 0
    for k in ("only_alternatives", "step_by_step", "explanations", "auto_review", "batch"):
        out[k] = bool(out[k])
    try:
        out["batch_size"] = min(10, max(2, int(out["batch_size"])))
    except (TypeError, ValueError):
        out["batch_size"] = 6
    out["custom"] = str(out["custom"] or "")[:2000]
    out["language"] = str(out["language"] or DEFAULT_PREFS["language"])[:60]
    return out


def prefs_text(prefs):
    p = prefs
    L = []
    if p["length"] == "personalizada" and p["custom"].strip():
        L.append("TAMANHO/FORMATO definido pelo usuário: " + p["custom"].strip())
    else:
        L.append(LENGTHS.get(p["length"], LENGTHS["media"]))
        if p["custom"].strip():
            L.append("Instruções extras do usuário (siga-as): " + p["custom"].strip())
    if p["lines"]:
        L.append(f"Limite: a resposta (texto final) deve ter NO MÁXIMO {p['lines']} linhas (cerca de 90 caracteres por linha).")
    L.append("Linguagem " + ("natural, simples e adequada ao nível escolar." if p["register"] == "natural"
                             else "formal, elaborada e acadêmica."))
    L.append("Nível de escolaridade do aluno: " + LEVELS.get(p["level"], LEVELS["medio"]) + ".")
    L.append("Estilo de escrita: " + STYLES.get(p["writing_style"], STYLES["neutro"]) + ".")
    L.append("Nível de detalhamento: " + DETAIL[p["detail"]] + ".")
    L.append(f"Idioma da resposta: {p['language']}.")
    if p["only_alternatives"]:
        L.append("MODO SOMENTE ALTERNATIVAS: em questões objetivas informe só a alternativa (deixe 'explicacao' vazia e 'passos' []). "
                 "Nas demais, dê uma resposta bem curta e direta, sem explicações.")
    else:
        L.append("Explicações: " + ("INCLUA 'explicacao' justificando a resposta." if p["explanations"]
                                    else "NÃO inclua explicações ('explicacao' vazia)."))
    L.append("Passo a passo: " + ("PREENCHA 'passos' com o desenvolvimento completo da resolução (cálculos incluídos)."
                                 if p["step_by_step"] and not p["only_alternatives"] else "deixe 'passos' como lista vazia, a menos que seja indispensável."))
    return "\n".join("- " + x for x in L)


def _question_prompt(q, doc_instr, hint):
    parts = []
    if doc_instr:
        parts.append(f"INSTRUÇÕES GERAIS DO DOCUMENTO: {doc_instr}")
    parts.append(f"QUESTÃO {q['number']} (tipo: {q['type']})")
    if q.get("context"):
        parts.append(f"CONTEXTO/TEXTO DE APOIO:\n{q['context']}")
    parts.append(f"ENUNCIADO:\n{q['statement']}")
    if q.get("alternatives"):
        parts.append("ALTERNATIVAS:\n" + "\n".join(f"{a['letter']}) {a['text']}" for a in q["alternatives"]))
    if q.get("status") != "ok":
        parts.append(f"AVISO: esta questão foi marcada como {q['status']}: {q.get('note', '')}. Responda só se for possível; senão explique em 'duvida'.")
    if q.get("custom_instruction", "").strip():
        parts.append("INSTRUÇÃO ESPECÍFICA DO USUÁRIO PARA ESTA QUESTÃO (prioridade máxima): " + q["custom_instruction"].strip())
    if hint:
        parts.append("OBSERVAÇÃO IMPORTANTE: " + hint)
    return "\n\n".join(parts)


def _page_images(q, pages, workdir, force=False):
    if not pages:
        return []
    pg = next((p for p in pages if p["n"] == q.get("page")), None)
    if not pg or not pg.get("image"):
        return []
    need = pg.get("scanned") or force or _FIG_WORDS.search(q["statement"] + " " + q.get("context", ""))
    return [(workdir / pg["image"]).read_bytes()] if need else []


def _letters(q):
    return [a["letter"].upper() for a in q.get("alternatives", []) if a.get("letter")]


def _norm_letter(raw, q):
    if raw in (None, "", "null"):
        return None
    s = str(raw).strip()
    letters = _letters(q)
    if q["type"] == "verdadeiro_falso" or re.search(r"[VF]\s*[-,/ ]\s*[VF]", s.upper()):
        return s.upper().replace(" ", "")
    m = re.search(r"[A-Za-z0-9]", s)
    if not m:
        return None
    L = m.group(0).upper()
    if letters and L not in letters:
        return None
    return L


def _to_list(x):
    if isinstance(x, list):
        return [str(i).strip() for i in x if str(i).strip()]
    if isinstance(x, str) and x.strip():
        return [x.strip()]
    return []


def compose(q, a, prefs):
    """Monta o texto final que aparece e vai para o documento (determinístico)."""
    letter, raw = a.get("letter"), (a.get("raw") or "").strip()
    is_vf = q["type"] == "verdadeiro_falso"
    alt = None
    if letter and not is_vf:
        alt = next((x for x in q.get("alternatives", []) if x["letter"].upper() == letter), None)
    if letter and not is_vf:
        main = f"{letter}) {alt['text']}" if alt and alt["text"] else f"{letter})"
    elif letter:
        main = letter
    else:
        main = raw
    if prefs["only_alternatives"] and letter:
        return main
    lines = [("Alternativa correta: " + main) if (letter and not is_vf) else (("Resposta: " + main) if letter else main)]
    if prefs["explanations"] and not prefs["only_alternatives"]:
        exp = (a.get("explanation") or "").strip()
        if exp and exp != raw:
            lines.append(("Explicação: " if letter else "") + exp)
        elif letter and raw and raw != main:
            lines.append("Explicação: " + raw)
    steps = a.get("steps") or []
    if steps and (prefs["step_by_step"] or q["type"] == "calculo") and not prefs["only_alternatives"]:
        numbered = []
        for i, st in enumerate(steps, 1):
            st = re.sub(r"^\s*\d+[\).:-]\s*", "", st)
            numbered.append(f"{i}. {st}")
        lines.append("Resolução:\n" + "\n".join(numbered))
    return "\n".join(lines).strip()


def _parse_answer(q, data, prefs, router, verification=None):
    a = {
        "raw": str(data.get("resposta") or "").strip(),
        "letter": _norm_letter(data.get("alternativa"), q) if q.get("alternatives") or q["type"] == "verdadeiro_falso" else None,
        "explanation": str(data.get("explicacao") or "").strip(),
        "steps": _to_list(data.get("passos")),
        "doubt": str(data.get("duvida") or "").strip() if data.get("duvida") not in (None, "null") else "",
        "provider": router.last_provider, "model": router.last_model,
        "edited": False, "review": None, "second_opinion": None,
    }
    try:
        a["confidence"] = min(1.0, max(0.0, float(data.get("confianca", 0.5))))
    except (TypeError, ValueError):
        a["confidence"] = 0.5
    v = data.get("verificacao") if isinstance(data.get("verificacao"), dict) else {}
    a["verification"] = mathcheck.verify(v.get("expressao"), v.get("resultado")) if v else {"status": "nao_verificavel"}
    if v:
        a["verification"]["expressao"] = v.get("expressao")
        a["verification"]["resultado"] = v.get("resultado")
    if q.get("alternatives") and not a["letter"] and data.get("alternativa") not in (None, "", "null"):
        a["doubt"] = (a["doubt"] + " " if a["doubt"] else "") + "A IA indicou uma alternativa que não existe na questão."
    a["text"] = compose(q, a, prefs)
    return a


def solve(router, q, ctx, hint=None, prefer_other=None, retry_math=True):
    """Resolve UMA questão. ctx: {doc_instr, prefs, pages, workdir}"""
    prefs = merge_prefs(ctx["prefs"])
    system = SYS_SOLVE + "\n\nPREFERÊNCIAS DO USUÁRIO:\n" + prefs_text(prefs)
    user = _question_prompt(q, ctx.get("doc_instr", ""), hint)
    images = _page_images(q, ctx.get("pages"), ctx["workdir"])
    try:
        try:
            data = _solve_call(router, system, user, images, prefer_other)
        except AllProvidersFailed as e:
            if images and any(k == "vision" for _, k, _ in e.failures):
                data = _solve_call(router, system, user, [], prefer_other)
                data["duvida"] = ((data.get("duvida") or "") + " (a IA configurada não lê imagens; a figura da questão não foi analisada)").strip()
            else:
                raise
    except ValueError as e:
        raise AllProvidersFailed([("IA", "format", str(e))])
    a = _parse_answer(q, data, prefs, router)
    if retry_math and a["verification"]["status"] == "divergente":
        v = a["verification"]
        hint2 = (f"Seu cálculo foi conferido por um programa: a expressão '{v.get('expressao')}' resulta em {v['computed']}, "
                 f"mas você informou {v.get('resultado')}. Refaça a resolução com cuidado e corrija o que estiver errado.")
        try:
            data2 = _solve_call(router, system, _question_prompt(q, ctx.get("doc_instr", ""), (hint + " " if hint else "") + hint2), images, prefer_other)
            a2 = _parse_answer(q, data2, prefs, router)
            a2["verification"]["retried"] = True
            if a2["verification"]["status"] != "divergente":
                return a2
            a2["doubt"] = (a2["doubt"] + " " if a2["doubt"] else "") + "O cálculo não pôde ser confirmado pela verificação automática."
            a2["confidence"] = min(a2["confidence"], 0.4)
            return a2
        except (AllProvidersFailed, ValueError):
            pass
        a["doubt"] = (a["doubt"] + " " if a["doubt"] else "") + "A verificação automática do cálculo divergiu."
        a["confidence"] = min(a["confidence"], 0.4)
    return a


def _solve_call(router, system, user, images, prefer_other):
    text = router.complete(system, user, images or None, prefer_other_than=prefer_other)
    from .questions import json_from_text
    try:
        return json_from_text(text)
    except ValueError:
        from . import config
        text = router.complete(system, user + "\n\nATENÇÃO: responda SOMENTE com o JSON pedido, válido e completo.", images or None,
                               max_tokens=min(16000, config.load()["limits"]["max_output_tokens"] * 2), prefer_other_than=prefer_other)
        try:
            return json_from_text(text)
        except ValueError:
            # última chance: usar o texto cru como resposta, com baixa confiança
            return {"resposta": text.strip()[:3000], "alternativa": None, "confianca": 0.3,
                    "duvida": "A IA não respondeu no formato esperado; confira esta resposta."}


SYS_BATCH_NOTE = """MODO LOTE (LOTE): você receberá VÁRIAS questões. IGNORE o formato de objeto único acima e responda SOMENTE com este JSON:
{"respostas": [{"id": "q1", "resposta": "...", "alternativa": null, "explicacao": "...", "passos": [], "verificacao": null, "confianca": 0.0, "duvida": null}]}
Inclua UMA entrada para CADA questão recebida, com exatamente o 'id' informado, cada campo seguindo as mesmas regras acima. Resolva cada questão de forma independente e com o mesmo cuidado."""


def plan_batches(questions, prefs, char_budget=7000):
    """Agrupa questões em lotes: menores quando o usuário pede respostas longas ou passo a passo."""
    cap = 3 if (prefs["length"] == "longa" or prefs["step_by_step"]) else 8
    size = max(1, min(int(prefs["batch_size"]), cap))
    batches, cur, chars = [], [], 0
    for q in questions:
        c = len(q["statement"]) + len(q.get("context", "")) + sum(len(a["text"]) for a in q["alternatives"])
        if cur and (len(cur) >= size or chars + c > char_budget):
            batches.append(cur)
            cur, chars = [], 0
        cur.append(q)
        chars += c
    if cur:
        batches.append(cur)
    return batches


def solve_batch(router, qs, ctx):
    """Resolve várias questões numa só chamada. Devolve {id: resposta}. O que a IA não devolver
    (ou vier com cálculo divergente) é refeito individualmente — nada fica sem resposta por causa do lote."""
    from .questions import json_from_text
    if len(qs) == 1:
        return {qs[0]["id"]: solve(router, qs[0], ctx)}
    prefs = merge_prefs(ctx["prefs"])
    system = SYS_SOLVE + "\n\n" + SYS_BATCH_NOTE + "\n\nPREFERÊNCIAS DO USUÁRIO:\n" + prefs_text(prefs)
    head = f"INSTRUÇÕES GERAIS DO DOCUMENTO: {ctx['doc_instr']}\n\n" if ctx.get("doc_instr") else ""
    user = head + "\n\n=====\n\n".join(f"ID: {q['id']}\n" + _question_prompt(q, "", None) for q in qs)
    images, seen = [], set()
    for q in qs:
        for im in _page_images(q, ctx.get("pages"), ctx["workdir"]):
            if hash(im) not in seen and len(images) < 3:
                seen.add(hash(im))
                images.append(im)
    data = None
    for attempt in range(2):
        try:
            try:
                text = router.complete(system, user, images or None)
            except AllProvidersFailed as e:
                if images and any(k == "vision" for _, k, _ in e.failures):
                    images = []
                    text = router.complete(system, user, None)
                else:
                    raise
            data = json_from_text(text)
            break
        except ValueError:
            user += "\n\nATENÇÃO: responda SOMENTE com o JSON pedido, completo e válido."
            big = True
    items = {}
    for it in (data or {}).get("respostas", []) if isinstance(data, dict) else []:
        if isinstance(it, dict) and it.get("id"):
            items[str(it["id"])] = it
    out = {}
    for q in qs:
        it = items.get(q["id"])
        a = _parse_answer(q, it, prefs, router) if it else None
        if a is None or a["verification"]["status"] == "divergente" or (not a["raw"] and not a["letter"]):
            a = solve(router, q, ctx)         # refaz sozinha: lote incompleto ou cálculo divergente
        out[q["id"]] = a
    return out


def review(router, questions, ctx, should_stop=None, progress=None):
    """Revisa respostas em lotes. Corrige automaticamente quando o revisor discorda."""
    prefs = merge_prefs(ctx["prefs"])
    todo = [q for q in questions if q.get("answer") and not q["answer"].get("edited") and q["state"] == "done"]
    changed = 0
    for i in range(0, len(todo), 4):
        if should_stop and should_stop():
            break
        batch = todo[i:i + 4]
        if progress:
            progress(i, len(todo))
        user = "\n\n=====\n\n".join(
            f"ID: {q['id']}\n" + _question_prompt(q, ctx.get("doc_instr", ""), None) +
            f"\n\nRESPOSTA DADA: {q['answer']['text']}" for q in batch)
        try:
            data = ask_json(router, SYS_REVIEW, user, None, max_tokens=3000)
        except (AllProvidersFailed, ValueError):
            for q in batch:
                q["answer"]["review"] = {"status": "nao_revisada", "note": "Revisão indisponível."}
            continue
        by_id = {r.get("id"): r for r in data.get("revisoes", []) if isinstance(r, dict)}
        for q in batch:
            r = by_id.get(q["id"])
            if not r:
                q["answer"]["review"] = {"status": "nao_revisada", "note": ""}
                continue
            sit, note = r.get("situacao"), str(r.get("observacao") or "")
            if sit == "corrigir":
                try:
                    old = q["answer"]
                    new = solve(router, q, ctx, hint=f"Uma revisão independente apontou possível erro na resposta anterior ({old['text'][:300]}): {note}. "
                                f"Reavalie do zero e dê a resposta correta." + (f" O revisor sugere a alternativa {r.get('alternativa_correta')}." if r.get("alternativa_correta") else ""))
                    new["review"] = {"status": "corrigida", "note": note}
                    q["answer"] = new
                    changed += 1
                except (AllProvidersFailed, ValueError):
                    q["answer"]["review"] = {"status": "duvida", "note": note}
                    q["answer"]["doubt"] = (q["answer"]["doubt"] + " " if q["answer"]["doubt"] else "") + "A revisão discorda: " + note
            elif sit == "duvida":
                q["answer"]["review"] = {"status": "duvida", "note": note}
                q["answer"]["doubt"] = (q["answer"]["doubt"] + " " if q["answer"]["doubt"] else "") + "Revisão com dúvida: " + note
            else:
                q["answer"]["review"] = {"status": "ok", "note": note}
    return changed


def second_opinion(router, q, ctx):
    """Nova análise independente (de preferência por OUTRA IA) e comparação."""
    prev = q["answer"]
    new = solve(router, q, ctx, prefer_other=prev.get("provider"))
    so = {"provider": new["provider"], "model": new["model"], "text": new["text"], "letter": new["letter"]}
    if prev.get("letter") or new.get("letter"):
        so["agree"] = (prev.get("letter") == new.get("letter"))
    else:
        so["agree"] = None
    prev["second_opinion"] = so
    if so["agree"] is False:
        prev["doubt"] = (prev["doubt"] + " " if prev["doubt"] else "") + f"A segunda análise discorda (alternativa {new.get('letter')})."
        prev["confidence"] = min(prev["confidence"], 0.5)
    return prev
