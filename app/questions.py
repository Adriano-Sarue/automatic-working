"""Identificação de questões no documento (IA + detecção local sem IA)."""
import json
import re

from . import extract as ex
from . import ocr
from .providers import AllProvidersFailed

CHUNK_CHARS = 9000
CHUNK_PAGES = 5   # no máximo de páginas com imagem por chamada

SYS_EXTRACT = """EXTRATOR_DE_QUESTOES
Você lê trechos de documentos escolares (provas, listas de exercícios, atividades) e identifica TODAS as questões.
Responda SOMENTE com um JSON válido, sem texto antes ou depois, neste formato:
{"instrucoes_documento": "instruções gerais do documento (ex.: 'responda com no máximo 5 linhas') ou ''",
 "questoes": [
  {"numero": "1", "tipo": "objetiva|discursiva|calculo|verdadeiro_falso|completar|outra",
   "enunciado": "enunciado COMPLETO, copiado fielmente do documento",
   "contexto": "texto de apoio/figura/tabela/gráfico que a questão usa (descreva figuras e gráficos em palavras) ou ''",
   "alternativas": [{"letra": "A", "texto": "..."}],
   "pagina": 1,
   "ancora": "as 6 a 10 primeiras palavras do enunciado, EXATAMENTE como estão no documento",
   "situacao": "ok|incompleta|ilegivel",
   "observacao": "o que faltou/está ilegível, se for o caso"}]}
Regras:
- NÃO invente questões, enunciados ou alternativas. Copie o que está no documento.
- Mantenha a numeração original (inclusive "1.a", "Questão 3", itens a), b) como questões separadas se forem pedidos separados).
- 'alternativas' fica [] quando não há alternativas. Em verdadeiro/falso, liste as afirmativas como alternativas (letras ou números originais).
- Se um texto de apoio é compartilhado por várias questões, repita-o em 'contexto' de cada uma.
- Se a questão está cortada, borrada ou depende de uma imagem que você não consegue ver, use situacao 'incompleta' ou 'ilegivel' e explique.
- O trecho pode começar no meio de uma questão do trecho anterior: ignore pedaços sem número que claramente sejam continuação já tratada.
- 'pagina' é o número da página indicado nos marcadores [PÁGINA n]."""


def json_from_text(text: str):
    """Extrai o primeiro objeto JSON de uma resposta (tolera ```json e vírgulas sobrando)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    start = t.find("{")
    if start == -1:
        raise ValueError("sem JSON")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                chunk = t[start:i + 1]
                try:
                    return json.loads(chunk)
                except ValueError:
                    return json.loads(re.sub(r",\s*([}\]])", r"\1", chunk))
    raise ValueError("JSON incompleto")


def salvage_questions(text):
    """Resposta cortada no meio: aproveita as questões que vieram completas."""
    i = text.find('"questoes"')
    k = text.find("[", i) if i != -1 else -1
    if k == -1:
        raise ValueError("sem lista de questões")
    dec, pos, out = json.JSONDecoder(), k + 1, []
    while True:
        b = text.find("{", pos)
        if b == -1:
            break
        try:
            obj, end = dec.raw_decode(text, b)
        except ValueError:
            break
        out.append(obj)
        pos = end
    if not out:
        raise ValueError("nenhuma questão completa")
    return {"instrucoes_documento": "", "questoes": out}


def ask_json(router, system, user, images=None, retries=1, max_tokens=None):
    """Chama a IA e garante JSON. Se vier vazio/cortado/inválido: aproveita o que der e refaz com limite maior."""
    mt = max_tokens
    text = router.complete(system, user, images, max_tokens=mt)
    for attempt in range(retries + 1):
        try:
            return json_from_text(text)
        except ValueError:
            if '"questoes"' in text:
                try:
                    return salvage_questions(text)
                except ValueError:
                    pass
            if attempt == retries:
                snippet = " ".join(text.split())[:120]
                raise ValueError("A IA respondeu em formato inválido" + (f" (início da resposta: “{snippet}”)" if snippet else
                                 " (resposta vazia: modelos de raciocínio podem gastar o limite 'pensando'; aumente o tamanho máximo "
                                 "de resposta em Configurações ou use outro modelo)") + ".")
            mt = min(16000, (mt or 4096) * 2)
            text = router.complete(system, user + "\n\nATENÇÃO: sua resposta anterior estava vazia, cortada ou inválida. "
                                   "Responda novamente SOMENTE com o JSON pedido, completo e válido, sem pensar em voz alta.",
                                   images, max_tokens=mt)


def build_chunks(pages, vision_ok):
    """Agrupa páginas em blocos: (texto_com_marcadores, [caminhos_de_imagem])"""
    chunks, cur_text, cur_imgs, cur_pages, size = [], [], [], [], 0

    def flush():
        nonlocal cur_text, cur_imgs, cur_pages, size
        if cur_text:
            chunks.append(("\n".join(cur_text), cur_imgs, cur_pages))
        cur_text, cur_imgs, cur_pages, size = [], [], [], 0

    for p in pages:
        imgs = []
        if vision_ok:
            if p.get("image"):
                imgs.append(p["image"])
            imgs += p.get("images", [])
        block = f"[PÁGINA {p['n']}]\n{p['text'].strip()}"
        if p.get("scanned") and not p["text"].strip():
            block += "\n(página digitalizada: o conteúdo está na imagem anexada)"
        if cur_text and (size + len(block) > CHUNK_CHARS or (imgs and len(cur_imgs) + len(imgs) > CHUNK_PAGES)):
            flush()
        cur_text.append(block)
        cur_imgs += imgs
        cur_pages.append(p)
        size += len(block)
    flush()
    return chunks


def _norm(s):
    return re.sub(r"\W+", "", (s or "").lower())


def merge_questions(found):
    """Remove duplicatas (mesma questão vista em dois trechos) e atribui IDs."""
    out, index = [], {}
    for q in found:
        key = (str(q.get("numero", "")).strip().lower(), _norm(q.get("ancora") or q.get("enunciado"))[:30])
        if key in index:
            old = out[index[key]]
            if len(q.get("enunciado", "")) > len(old.get("enunciado", "")):
                out[index[key]] = q
            continue
        index[key] = len(out)
        out.append(q)
    return out


def normalize_question(raw, i):
    tipo = raw.get("tipo", "outra")
    alts = []
    for a in raw.get("alternativas") or []:
        if isinstance(a, dict):
            alts.append({"letter": str(a.get("letra", "")).strip(), "text": str(a.get("texto", "")).strip()})
        elif isinstance(a, str):
            m = re.match(r"^\(?([A-Za-z0-9])[\)\.\-]\s*(.*)$", a.strip(), re.S)
            alts.append({"letter": m.group(1) if m else "", "text": m.group(2) if m else a})
    sit = raw.get("situacao", "ok")
    return {
        "id": f"q{i}",
        "number": str(raw.get("numero", i)).strip(),
        "type": tipo if tipo in ("objetiva", "discursiva", "calculo", "verdadeiro_falso", "completar", "outra") else "outra",
        "statement": str(raw.get("enunciado", "")).strip(),
        "context": str(raw.get("contexto", "") or "").strip(),
        "alternatives": alts,
        "page": int(raw["pagina"]) if str(raw.get("pagina", "")).isdigit() else 1,
        "anchor": str(raw.get("ancora", "") or "").strip(),
        "status": sit if sit in ("ok", "incompleta", "ilegivel") else "ok",
        "note": str(raw.get("observacao", "") or "").strip(),
        "custom_instruction": "",
        "answer": None,
        "state": "pending",
    }


def _ocr_pages(pages, workdir, progress):
    """Preenche o texto das páginas digitalizadas com OCR local (sem enviar nada à internet)."""
    out = []
    for i, p in enumerate(pages):
        if p.get("scanned") and not p["text"].strip() and p.get("image"):
            if progress:
                progress(0, 1)
            txt = ocr.ocr_image(workdir / p["image"])
            p = dict(p, text=(ocr.NOTE + "\n" + txt) if txt.strip() else "", ocr=True)
        out.append(p)
    return out


def identify(router, pages, workdir, vision_ok, progress=None, should_stop=None):
    """Percorre o documento em blocos e devolve (instruções_do_documento, questões)."""
    blind = [p for p in pages if p.get("scanned") and not p["text"].strip() and p.get("image")]
    if blind and not vision_ok:
        if ocr.available():                      # nenhuma IA autorizada lê imagens: lê localmente (OCR)
            pages = _ocr_pages(pages, workdir, progress)
        elif len(blind) == len(pages):
            raise ValueError("Este arquivo é uma imagem/documento digitalizado e nenhuma das IAs autorizadas lê imagens. "
                             "Habilite uma IA com visão (Gemini, Claude, ChatGPT, modelo local com visão) em 'Configurações de IA', "
                             "ou instale o leitor de imagens local (veja o LEIA-ME, seção 'Leitor de imagens').")
        else:
            pages = [p for p in pages if p not in blind]   # segue só com as páginas que têm texto
    chunks = build_chunks(pages, vision_ok)
    found, instr = [], []
    for ci, (text, img_paths, chunk_pages) in enumerate(chunks):
        if should_stop and should_stop():
            break
        if progress:
            progress(ci, len(chunks))
        images = [(workdir / p).read_bytes() for p in img_paths]
        user = f"Trecho {ci + 1} de {len(chunks)} do documento:\n\n{text}"
        if images:
            user += f"\n\n({len(images)} imagem(ns) anexada(s): páginas/figuras do trecho.)"
        try:
            data = ask_json(router, SYS_EXTRACT, user, images or None, max_tokens=6000)
        except AllProvidersFailed:
            if not (images and ocr.available()):
                raise
            # as IAs com visão falharam (cota/sobrecarga): tenta de novo só com texto lido localmente (OCR)
            ocr_pages = _ocr_pages(chunk_pages, workdir, None)
            text2 = "\n".join(f"[PÁGINA {p['n']}]\n{p['text'].strip()}" for p in ocr_pages)
            data = ask_json(router, SYS_EXTRACT, f"Trecho {ci + 1} de {len(chunks)} do documento:\n\n{text2}", None, max_tokens=6000)
        if data.get("instrucoes_documento"):
            instr.append(str(data["instrucoes_documento"]).strip())
        found += [q for q in (data.get("questoes") or []) if isinstance(q, dict)]
    merged = merge_questions(found)
    qs = [normalize_question(q, i + 1) for i, q in enumerate(merged)]
    return " ".join(dict.fromkeys(instr)), qs


# ---------------- Detecção local, sem IA (menos precisa) ----------------
_Q_RE = re.compile(r"^\s*(?:quest[ãa]o\s*)?(\d{1,3})\s*(?:[\)\.\-–:]|\s-\s)\s*(\S.*)$", re.I)
_A_RE = re.compile(r"^\s*\(?([A-Ea-e])\s*[\)\.\-–]\s*(\S.*)$")


def detect_local(pages):
    """Detecta questões numeradas por regras simples. Só funciona com texto (não imagem)."""
    qs, cur = [], None
    for p in pages:
        for line in p["text"].split("\n"):
            m = _Q_RE.match(line)
            a = _A_RE.match(line)
            if m and not (a and cur and cur["alternatives"] is not None and len(m.group(1)) > 2):
                cur = {"numero": m.group(1), "enunciado": m.group(2).strip(), "alternativas": [],
                       "pagina": p["n"], "ancora": " ".join(m.group(2).split()[:8])}
                qs.append(cur)
            elif a and cur is not None:
                cur["alternativas"].append({"letra": a.group(1).upper(), "texto": a.group(2).strip()})
            elif cur is not None and line.strip():
                if cur["alternativas"]:
                    cur["alternativas"][-1]["texto"] += " " + line.strip()
                else:
                    cur["enunciado"] += " " + line.strip()
    out = []
    for i, q in enumerate(qs, 1):
        q["tipo"] = "objetiva" if len(q["alternativas"]) >= 2 else "discursiva"
        out.append(normalize_question(q, i))
    return out
