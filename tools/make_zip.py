"""Gera dist/Resolvedor-de-Atividades.zip pronto para distribuir (sem dados/chaves/.venv)."""
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "dados", "__pycache__", ".pytest_cache", "dist"}
EXEC = {"iniciar.sh", "Iniciar.command"}


def main():
    out = ROOT / "dist" / "Resolvedor-de-Atividades.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(ROOT.rglob("*")):
            rel = p.relative_to(ROOT)
            if p.is_dir() or SKIP_DIRS & set(rel.parts) or p.suffix in (".pyc", ".zip", ".tmp"):
                continue
            info = zipfile.ZipInfo(f"Resolvedor-de-Atividades/{rel.as_posix()}", time.localtime(p.stat().st_mtime)[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if rel.name in EXEC else 0o644
            info.external_attr = (mode | 0o100000) << 16
            data = p.read_bytes()
            if p.suffix == ".bat":
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            z.writestr(info, data)
    print(f"ZIP criado: {out} ({out.stat().st_size / 1024:.0f} KB)")
    ext = ROOT / "dist" / "extensao-chrome.zip"
    with zipfile.ZipFile(ext, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted((ROOT / "extensao-chrome").rglob("*")):
            if p.is_file():
                z.write(p, "extensao-chrome/" + p.relative_to(ROOT / "extensao-chrome").as_posix())
    print(f"ZIP criado: {ext} ({ext.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    sys.exit(main())
