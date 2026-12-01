"""Leitura dos arquivos enviados: texto por página + imagens das páginas.

O arquivo original NUNCA é modificado: tudo é lido e as imagens/ textos extraídos
ficam em arquivos separados dentro da pasta do documento.
"""
import io
import re
from pathlib import Path

ALLOWED = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".png": "image", ".jpg": "image", ".jpeg": "image"}
MAX_BYTES = 60 * 1024 * 1024
MAX_PAGES = 200
RENDER_MAX_SIDE = 1800


class ExtractError(Exception):
    pass


def sniff(data: bytes, ext: str) -> bool:
    """Confere o conteúdo real do arquivo (não confia só na extensão)."""
    if ext == ".pdf":
        return data[:1024].find(b"%PDF-") != -1
    if ext == ".docx":
        return data[:4] == b"PK\x03\x04"
    if ext == ".png":
        return data[:8] == b"\x89PNG\r\n\x1a\n"
    if ext in (".jpg", ".jpeg"):
        return data[:3] == b"\xff\xd8\xff"
    if ext == ".txt":
        return b"\x00" not in data[:4096]
    return False


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            t = data.decode(enc)
            if enc == "utf-16" and not data[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            return t
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _normalize_image(data: bytes) -> bytes:
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(data))
    im = ImageOps.exif_transpose(im)
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, "white")
        try:
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
        except Exception:
            bg.paste(im.convert("RGB"))
        im = bg
    w, h = im.size
    s = max(w, h)
    if s > RENDER_MAX_SIDE:
        f = RENDER_MAX_SIDE / s
        im = im.resize((max(1, int(w * f)), max(1, int(h * f))))
    out = io.BytesIO()
    im.save(out, "PNG", optimize=True)
    return out.getvalue()


def extract(path: Path, kind: str, workdir: Path) -> dict:
    """Retorna {"pages":[{"n","text","image":relpath|None,"scanned":bool}], "kind", ...}"""
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "pages").mkdir(exist_ok=True)
    if kind == "pdf":
        return _pdf(path, workdir)
    if kind == "docx":
        return _docx(path, workdir)
    if kind == "txt":
        return _txt(path)
    if kind == "image":
        return _image(path, workdir)
    raise ExtractError("Formato não suportado.")


def _render_pdf_page(page, out: Path):
    import pymupdf
    rect = page.rect
    zoom = min(2.2, RENDER_MAX_SIDE / max(rect.width, rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    pix.save(str(out))


def _pdf(path: Path, workdir: Path) -> dict:
    import pymupdf
    try:
        doc = pymupdf.open(str(path))
    except Exception as e:
        raise ExtractError(f"Não foi possível abrir o PDF (pode estar corrompido): {e}")
    if doc.needs_pass:
        raise ExtractError("O PDF está protegido por senha. Remova a senha e envie novamente.")
    if doc.page_count > MAX_PAGES:
        raise ExtractError(f"O PDF tem {doc.page_count} páginas (máximo {MAX_PAGES}).")
    pages = []
    for i, page in enumerate(doc, start=1):
        text = page.get_text("text") or ""
        has_img = bool(page.get_images(full=False)) or len(page.get_drawings()) > 15
        scanned = len(text.strip()) < 40
        img = None
        if scanned or has_img:
            rel = f"pages/p{i}.png"
            _render_pdf_page(page, workdir / rel)
            img = rel
        pages.append({"n": i, "text": text, "image": img, "scanned": scanned, "has_figures": has_img and not scanned})
    doc.close()
    return {"kind": "pdf", "pages": pages}


def _docx(path: Path, workdir: Path) -> dict:
    import docx
    from docx.oxml.ns import qn
    try:
        d = docx.Document(str(path))
    except Exception as e:
        raise ExtractError(f"Não foi possível abrir o DOCX: {e}")
    lines, images = [], []
    part = d.part

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"

    def raw_text(p):
        """Texto do parágrafo incluindo equações do Word (que p.text ignora)."""
        out = []
        for n in p._p.iter():
            if n.tag in (W + "t", M + "t"):
                out.append(n.text or "")
            elif n.tag == W + "tab":
                out.append("\t")
            elif n.tag in (W + "br", W + "cr"):
                out.append("\n")
        return "".join(out)

    def para_text(p):
        t = raw_text(p)
        for blip in p._p.iter(qn("a:blip")):
            rid = blip.get(qn("r:embed"))
            try:
                rel = part.related_parts[rid]
                ct = rel.content_type
                if ct in ("image/png", "image/jpeg"):
                    idx = len(images) + 1
                    rpath = f"pages/img{idx}.png"
                    (workdir / rpath).write_bytes(_normalize_image(rel.blob))
                    images.append(rpath)
                    t += f" [IMAGEM {idx}]"
            except Exception:
                t += " [IMAGEM NÃO LEGÍVEL]"
        return t

    from docx.table import Table
    from docx.text.paragraph import Paragraph
    for el in d.element.body.iterchildren():
        if el.tag == qn("w:p"):
            lines.append(para_text(Paragraph(el, d)))
        elif el.tag == qn("w:tbl"):
            tbl = Table(el, d)
            for row in tbl.rows:
                cells, seen = [], set()
                for c in row.cells:
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    cells.append(" ".join(para_text(p) for p in c.paragraphs).strip())
                lines.append(" | ".join(cells))
    return _paginate_text("\n".join(lines), "docx", images)


def _txt(path: Path) -> dict:
    return _paginate_text(_decode(path.read_bytes()), "txt", [])


def _paginate_text(text: str, kind: str, images: list) -> dict:
    """Divide o texto em 'páginas virtuais' (~3500 caracteres) em quebras de linha."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ExtractError("O arquivo não contém texto legível.")
    pages, buf, size = [], [], 0
    for line in text.split("\n"):
        if size + len(line) > 3500 and buf:
            pages.append("\n".join(buf))
            buf, size = [], 0
        buf.append(line)
        size += len(line) + 1
    if buf:
        pages.append("\n".join(buf))
    out = []
    for i, t in enumerate(pages, 1):
        imgs = [images[int(m) - 1] for m in re.findall(r"\[IMAGEM (\d+)\]", t) if int(m) <= len(images)]
        out.append({"n": i, "text": t, "image": None, "images": imgs, "scanned": False})
    return {"kind": kind, "pages": out, "virtual_pages": True}


def _image(path: Path, workdir: Path) -> dict:
    try:
        png = _normalize_image(path.read_bytes())
    except Exception as e:
        raise ExtractError(f"Não foi possível abrir a imagem: {e}")
    (workdir / "pages" / "p1.png").write_bytes(png)
    return {"kind": "image", "pages": [{"n": 1, "text": "", "image": "pages/p1.png", "scanned": True}]}
