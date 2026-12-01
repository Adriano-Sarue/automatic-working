"""Leitor de imagens local (OCR), opcional. Permite que IAs que só leem texto resolvam prints e digitalizados.

Usa o RapidOCR (instalado à parte, de forma opcional). Perde alguns acentos e não entende figuras/gráficos,
por isso só é usado quando nenhuma IA autorizada lê imagens ou quando as IAs com visão falham.
"""
import statistics
import threading

_engine = None
_lock = threading.Lock()


def available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def _get():
    global _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR
            _engine = RapidOCR()
        return _engine


def ocr_image(path) -> str:
    """Texto da imagem, linha por linha, na ordem de leitura."""
    res, _ = _get()(str(path))
    if not res:
        return ""
    items = []
    for box, txt, _score in res:
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        items.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), txt))
    items.sort(key=lambda t: t[0])
    tol = 0.6 * statistics.median(i[1] for i in items)
    lines, cur, cy = [], [], None
    for yc, h, x, t in items:
        if cy is None or abs(yc - cy) <= tol:
            cur.append((x, t))
            cy = yc if cy is None else (cy + yc) / 2
        else:
            lines.append(cur)
            cur, cy = [(x, t)], yc
    if cur:
        lines.append(cur)
    return "\n".join("  ".join(t for _, t in sorted(l)) for l in lines)


NOTE = "(texto obtido por leitura automática de imagem — OCR: pode haver acentos perdidos, letras trocadas e símbolos errados; interprete pelo contexto)"
