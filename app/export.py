"""Exportação do documento respondido (TXT, DOCX, PDF).

- Sempre trabalha numa CÓPIA: o arquivo original nunca é alterado.
- Mesmo formato do original: DOCX/TXT recebem as respostas dentro do próprio texto;
  PDF recebe respostas nos espaços em branco sob cada questão (e, se não couber,
  em uma página de complemento logo após a página da questão).
"""
import copy
import re
import unicodedata
from pathlib import Path

from . import storage

FONT_DIR = Path(__file__).resolve().parent / "fonts"
FONT = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD = FONT_DIR / "DejaVuSans-Bold.ttf"
GREEN = (0.04, 0.42, 0.23)
_ALT_RE = re.compile(r"^\s*\(?([A-Ea-e])\s*[\)\.\-–]\s*\S")
_BLANK_RE = re.compile(r"^[\s_\.\-–—…]{6,}$")


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def answer_text(q):
    """Texto da resposta que vai para o documento (None se não houver)."""
    a = q.get("answer")
    if not a or not a.get("text"):
        return None
    t = a["text"].strip()
    if a.get("doubt") and not a.get("edited"):
        t += f"\nAtenção: {a['doubt'].strip()}"
    return t


def _key(q):
    for src in (q.get("anchor"), q.get("statement")):
        k = norm(src)[:40]
        if len(k) >= 8:
            return k
    return norm(q.get("statement"))[:20]


def locate(texts, questions, key_len=40):
    """Acha em qual parágrafo/linha começa cada questão. Retorna lista de índices (ou None)."""
    normed = [norm(t) for t in texts]
    res, pos = [], 0
    for q in questions:
        k = _key(q)[:key_len]
        found = None
        if k:
            for i in range(pos, len(texts)):
                joined = normed[i] + (normed[i + 1] if i + 1 < len(normed) else "")
                if k in normed[i] or (k in joined and normed[i] and k.startswith(normed[i][:12])):
                    found = i
                    break
            if found is None and len(k) > 16:
                k2 = k[:16]
                for i in range(pos, len(texts)):
                    if k2 in normed[i]:
                        found = i
                        break
        res.append(found)
        if found is not None:
            pos = found + 1
    return res


def _blocks(starts, n):
    """Para cada questão localizada: (início, fim_exclusivo)."""
    order = sorted((s, i) for i, s in enumerate(starts) if s is not None)
    out = {}
    for j, (s, i) in enumerate(order):
        e = order[j + 1][0] if j + 1 < len(order) else n
        out[i] = (s, max(e, s + 1))
    return out


# ------------------------------------------------------------------ TXT
def export_txt(st, content, orig_path, out):
    qs = [q for q in st["questions"]]
    if st["kind"] == "txt":
        lines = _read_txt(orig_path)
        starts = locate(lines, qs)
        blocks = _blocks(starts, len(lines))
        inserts, unplaced = {}, []
        for i, q in enumerate(qs):
            t = answer_text(q)
            if not t:
                continue
            if i not in blocks:
                unplaced.append(q)
                continue
            s, e = blocks[i]
            last = e - 1
            while last > s and not lines[last].strip():
                last -= 1
            body = ["", ">>> RESPOSTA: " + t.replace("\n", "\n    ")]
            inserts.setdefault(last, []).extend(body)
        res = []
        for i, l in enumerate(lines):
            res.append(l)
            res.extend(inserts.get(i, []))
        if unplaced:
            res += ["", "=" * 60, "RESPOSTAS (questões não localizadas no texto)", "=" * 60]
            for q in unplaced:
                res += [f"Questão {q['number']}:", answer_text(q), ""]
        text = "\n".join(res) + "\n"
    else:
        parts = [f"{st['name']} — RESPONDIDO", "=" * 60, ""]
        for q in qs:
            parts.append(f"QUESTÃO {q['number']}")
            if q.get("context"):
                parts.append(q["context"])
            parts.append(q["statement"])
            for a in q.get("alternatives", []):
                parts.append(f"  {a['letter']}) {a['text']}")
            parts.append("")
            parts.append(">>> RESPOSTA: " + (answer_text(q) or "[sem resposta]").replace("\n", "\n    "))
            parts += ["", "-" * 60, ""]
        text = "\n".join(parts)
    Path(out).write_text(text, encoding="utf-8")


def _read_txt(p):
    from .extract import _decode
    return _decode(Path(p).read_bytes()).replace("\r\n", "\n").replace("\r", "\n").split("\n")


# ------------------------------------------------------------------ DOCX
def _docx_add_answer_paragraph(ref_par, text, docx_mod):
    from docx.enum.text import WD_COLOR_INDEX  # noqa: F401
    from docx.oxml import OxmlElement
    from docx.shared import Pt, RGBColor
    from docx.text.paragraph import Paragraph
    new_p = OxmlElement("w:p")
    ref_par._p.addnext(new_p)
    par = Paragraph(new_p, ref_par._parent)
    for i, line in enumerate(text.split("\n")):
        run = par.add_run(line)
        run.font.color.rgb = RGBColor(0x0A, 0x6B, 0x3A)
        run.font.size = Pt(10.5)
        run.bold = i == 0 and line.startswith(("Alternativa", "Resposta"))
        if i < len(text.split("\n")) - 1:
            run.add_break()
    return par


def _set_para_text(par, text):
    from docx.shared import Pt, RGBColor
    for r in list(par.runs):
        r._r.getparent().remove(r._r)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        run = par.add_run(line)
        run.font.color.rgb = RGBColor(0x0A, 0x6B, 0x3A)
        run.font.size = Pt(10.5)
        if i < len(lines) - 1:
            run.add_break()


def _highlight(par):
    from docx.enum.text import WD_COLOR_INDEX
    for r in par.runs:
        r.font.highlight_color = WD_COLOR_INDEX.BRIGHT_GREEN
        r.bold = True


def export_docx(st, content, orig_path, out):
    import docx
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    qs = st["questions"]
    if st["kind"] != "docx":
        return _docx_reconstruct(st, content, out)
    d = docx.Document(str(orig_path))
    paras = [Paragraph(p, d._body) for p in d.element.body.iter(qn("w:p"))]
    texts = [p.text for p in paras]
    starts = locate(texts, qs)
    blocks = _blocks(starts, len(paras))
    unplaced = []
    for i, q in enumerate(qs):
        t = answer_text(q)
        if not t:
            continue
        if i not in blocks:
            unplaced.append(q)
            continue
        s, e = blocks[i]
        letter = (q["answer"].get("letter") or "").upper()
        if letter and q["type"] != "verdadeiro_falso":
            for k in range(s, e):
                m = _ALT_RE.match(texts[k])
                if m and m.group(1).upper() == letter:
                    _highlight(paras[k])
                    break
        blanks = [k for k in range(s + 1, e) if _BLANK_RE.match(texts[k]) and paras[k].text.strip()]
        if blanks:       # espaço de resposta (linhas ____): escreve ali
            _set_para_text(paras[blanks[0]], t)
            for k in blanks[1:]:
                paras[k]._p.getparent().remove(paras[k]._p)
        else:
            last = e - 1
            while last > s and not texts[last].strip():
                last -= 1
            _docx_add_answer_paragraph(paras[last], t, docx)
    if unplaced:
        _docx_append_unplaced(d, unplaced)
    d.save(str(out))


def _docx_append_unplaced(d, qs):
    from docx.shared import RGBColor
    d.add_page_break()
    d.add_heading("Respostas (questões não localizadas no texto)", level=2)
    for q in qs:
        p = d.add_paragraph()
        r = p.add_run(f"Questão {q['number']}: ")
        r.bold = True
        r2 = p.add_run(answer_text(q))
        r2.font.color.rgb = RGBColor(0x0A, 0x6B, 0x3A)


def _docx_reconstruct(st, content, out):
    import docx
    from docx.shared import Pt, RGBColor
    d = docx.Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    d.add_heading(f"{Path(st['name']).stem} — respondido", level=1)
    for q in st["questions"]:
        h = d.add_paragraph()
        h.add_run(f"Questão {q['number']}").bold = True
        if q.get("context"):
            d.add_paragraph(q["context"]).italic = True
        d.add_paragraph(q["statement"])
        letter = ((q.get("answer") or {}).get("letter") or "").upper()
        for a in q.get("alternatives", []):
            p = d.add_paragraph(f"{a['letter']}) {a['text']}")
            p.paragraph_format.left_indent = Pt(18)
            if letter and a["letter"].upper() == letter and q["type"] != "verdadeiro_falso":
                _highlight(p)
        t = answer_text(q) or "[sem resposta]"
        p = d.add_paragraph()
        for i, line in enumerate(t.split("\n")):
            r = p.add_run(line)
            r.font.color.rgb = RGBColor(0x0A, 0x6B, 0x3A)
            if i < len(t.split("\n")) - 1:
                r.add_break()
    d.save(str(out))


# ------------------------------------------------------------------ PDF
def _pdf_safe(s):
    """Para fontes sem Unicode completo (não usamos, mas garante um fallback)."""
    return s


def export_pdf(st, content, orig_path, out):
    if st["kind"] == "pdf":
        return _pdf_inplace(st, content, orig_path, out)
    return _pdf_reconstruct(st, content, orig_path, out)


def _page_lines(page):
    """Linhas de texto da página: [(texto, Rect)] em ordem de leitura."""
    import pymupdf
    out = []
    for b in page.get_text("dict").get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            txt = "".join(sp["text"] for sp in ln["spans"]).strip()
            if txt:
                out.append((txt, pymupdf.Rect(ln["bbox"])))
    out.sort(key=lambda t: (round(t[1].y0 / 3), t[1].x0))
    return out


def _pdf_inplace(st, content, orig_path, out):
    import pymupdf
    doc = pymupdf.open(str(orig_path))
    qs_by_page = {}
    for q in st["questions"]:
        if answer_text(q):
            qs_by_page.setdefault(max(1, min(q["page"], doc.page_count)), []).append(q)
    overflow = {}   # número da página -> [(questão, texto)]
    for pno, qs in qs_by_page.items():
        page = doc[pno - 1]
        lines = _page_lines(page)
        texts = [t for t, _ in lines]
        starts = locate(texts, qs)
        blocks = _blocks(starts, len(lines))
        img_rects = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
        for i, q in enumerate(qs):
            t = answer_text(q)
            if i not in blocks:
                overflow.setdefault(pno, []).append((q, t))
                continue
            s, e = blocks[i]
            letter = (q["answer"].get("letter") or "").upper()
            if letter and q["type"] != "verdadeiro_falso":
                _pdf_highlight_alt(page, lines, s, e, letter)
            block_rect = lines[s][1]
            for k in range(s, e):
                block_rect |= lines[k][1]
            nxt = lines[e][1].y0 if e < len(lines) else page.rect.height - 28
            top, bottom = block_rect.y1 + 3, nxt - 3
            x0 = max(28, lines[s][1].x0)
            rect = pymupdf.Rect(x0, top, page.rect.width - 28, bottom)
            ok = False
            if rect.height >= 14 and not any(rect.intersects(r) for r in img_rects):
                ok = _pdf_textbox(page, rect, t) >= 0
            if not ok:
                overflow.setdefault(pno, []).append((q, t))
        # questões desta página sem texto ancorável já foram para overflow
    # páginas de complemento (de trás para frente, para não bagunçar os índices)
    for pno in sorted(overflow, reverse=True):
        _pdf_overflow_pages(doc, pno, overflow[pno])
    doc.save(str(out), garbage=3, deflate=True)
    doc.close()


def _pdf_highlight_alt(page, lines, s, e, letter):
    import pymupdf
    hit = None
    for k in range(s, e):
        m = _ALT_RE.match(lines[k][0])
        if m and m.group(1).upper() == letter:
            hit = k
            break
    if hit is None:
        return
    rects = [lines[hit][1]]
    for k in range(hit + 1, e):    # linhas de continuação da alternativa
        if _ALT_RE.match(lines[k][0]) or lines[k][1].y0 - rects[-1].y1 > 6 or abs(lines[k][1].x0 - lines[hit][1].x0) > 60:
            break
        rects.append(lines[k][1])
    for r in rects:
        a = page.add_highlight_annot(r)
        a.set_colors(stroke=(0.2, 0.9, 0.35))
        a.update()


def _pdf_textbox(page, rect, text, size=9.5):
    page.insert_font(fontname="dj", fontfile=str(FONT))
    return page.insert_textbox(rect, text, fontsize=size, fontname="dj", color=GREEN, align=0)


def _pdf_overflow_pages(doc, pno, items):
    """Insere página(s) de complemento logo depois da página `pno`."""
    import pymupdf
    ref = doc[pno - 1]
    w, h = ref.rect.width, ref.rect.height
    at = pno
    queue = list(items)
    first = True
    while queue:
        page = doc.new_page(pno=at, width=w, height=h)
        at += 1
        page.insert_font(fontname="dj", fontfile=str(FONT))
        page.insert_font(fontname="djb", fontfile=str(FONT_BOLD))
        title = f"Respostas — complemento da página {pno}" if first else f"Respostas — complemento da página {pno} (continuação)"
        page.insert_text((40, 50), title, fontsize=13, fontname="djb", color=GREEN)
        y = 72
        first = False
        while queue:
            q, t = queue[0]
            head = f"Questão {q['number']}"
            body = t
            # estima altura: mede com insert_textbox em uma página temporária (get_text_length por linha)
            height = _measure(body, w - 80) + 22
            if y + height > h - 40 and y > 80:
                break
            rect = pymupdf.Rect(40, y + 16, w - 40, min(h - 36, y + height + 400) if height > h - 120 else y + height)
            page.insert_text((40, y + 10), head, fontsize=10, fontname="djb", color=(0, 0, 0))
            rc = page.insert_textbox(rect, body, fontsize=9.5, fontname="dj", color=GREEN)
            queue.pop(0)
            if rc < 0:   # resposta gigante: corta o excedente em nova página
                half = body[: int(len(body) * 0.5)]
                queue.insert(0, (q, "(continua) " + body[len(half):]))
                break
            y += height + 8


def _measure(text, width, size=9.5):
    import pymupdf
    font = pymupdf.Font(fontfile=str(FONT))
    n = 0
    for para in text.split("\n"):
        words, cur = para.split(" "), ""
        n += 1
        for w in words:
            trial = (cur + " " + w).strip()
            if font.text_length(trial, fontsize=size) > width and cur:
                n += 1
                cur = w
            else:
                cur = trial
    return n * size * 1.35 + 4


def _pdf_reconstruct(st, content, orig_path, out):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer
    from xml.sax.saxutils import escape
    for name, f in (("DJ", FONT), ("DJB", FONT_BOLD)):
        if name not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(name, str(f)))
    base = ParagraphStyle("b", fontName="DJ", fontSize=10, leading=14)
    head = ParagraphStyle("h", parent=base, fontName="DJB", fontSize=11, spaceBefore=10)
    ans = ParagraphStyle("a", parent=base, textColor="#0a6b3a", leftIndent=8)
    alt = ParagraphStyle("alt", parent=base, leftIndent=16)
    title = ParagraphStyle("t", parent=base, fontName="DJB", fontSize=16, leading=22, spaceAfter=8)

    def P(text, style):
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    story = []
    if st["kind"] == "image":
        from PIL import Image as PILImage
        img_path = storage.doc_path(st["id"]) / "pages" / "p1.png"
        iw, ih = PILImage.open(img_path).size
        maxw, maxh = A4[0] - 4 * cm, A4[1] - 5 * cm
        sc = min(maxw / iw, maxh / ih)
        story += [P("Documento original (imagem)", head), Image(str(img_path), iw * sc, ih * sc), PageBreak()]
    story.append(P(f"{Path(st['name']).stem} — respondido", title))
    for q in st["questions"]:
        story.append(P(f"Questão {q['number']}", head))
        if q.get("context"):
            story.append(P(q["context"], base))
        story.append(P(q["statement"], base))
        letter = ((q.get("answer") or {}).get("letter") or "").upper()
        for a in q.get("alternatives", []):
            line = escape(f"{a['letter']}) {a['text']}")
            if letter and a["letter"].upper() == letter and q["type"] != "verdadeiro_falso":
                line = f'<font name="DJB" backColor="#b8f5c8">{line}</font>'
            story.append(Paragraph(line, alt))
        story += [Spacer(1, 4), P(answer_text(q) or "[sem resposta]", ans)]
    SimpleDocTemplate(str(out), pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                      title=f"{st['name']} (respondido)").build(story)


# ------------------------------------------------------------------ ponto de entrada
def export(doc_id, fmt):
    """Gera o arquivo respondido. fmt: pdf | docx | txt | original. Retorna (caminho, mimetype, nome)."""
    from . import docs
    st = docs.load(doc_id)
    content = docs.content(doc_id)
    d = storage.doc_path(doc_id)
    orig = d / f"original{st['ext']}"
    if fmt == "original":
        fmt = {"pdf": "pdf", "docx": "docx", "txt": "txt", "image": "pdf"}[st["kind"]]
    if fmt not in ("pdf", "docx", "txt"):
        raise ValueError("Formato inválido.")
    exp = d / "exports"
    exp.mkdir(exist_ok=True)
    stem = re.sub(r"[^\w\-. ]+", "_", Path(st["name"]).stem)[:80] or "documento"
    name = f"{stem}_respondido.{fmt}"
    out = exp / name
    {"pdf": export_pdf, "docx": export_docx, "txt": export_txt}[fmt](st, content, orig, out)
    mime = {"pdf": "application/pdf", "txt": "text/plain; charset=utf-8",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}[fmt]
    return out, mime, name
