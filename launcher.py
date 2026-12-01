"""Instala tudo sozinho (na primeira vez) e abre o programa.

Usa apenas a biblioteca padrão do Python, então roda em qualquer instalação.
Chamado por INICIAR.bat (Windows), iniciar.sh (Linux) e Iniciar.command (Mac).
"""
import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
REQ = ROOT / "requirements.txt"
MARK = VENV / ".deps_ok"


def say(msg=""):
    print(msg, flush=True)


def fail(msg):
    say("\n" + "=" * 64)
    say("  NÃO FOI POSSÍVEL INICIAR")
    say("=" * 64)
    say(msg)
    say("\nSe precisar de ajuda, leia a seção 'Problemas comuns' do arquivo LEIA-ME.md.")
    sys.exit(1)


def venv_python():
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def main():
    if sys.version_info < (3, 9):
        fail(f"Seu Python é o {sys.version.split()[0]}, mas é preciso o Python 3.9 ou mais novo.\n"
             "Baixe em https://www.python.org/downloads/ (marque 'Add Python to PATH' ao instalar).")
    say("\n  Automatic Study System\n  --------------------------------")

    py = venv_python()
    if not py.exists():
        say("  [1/3] Preparando o ambiente (só na primeira vez)...")
        try:
            venv.EnvBuilder(with_pip=True, clear=False).create(str(VENV))
        except Exception as e:
            hint = ""
            if sys.platform.startswith("linux"):
                hint = "\nNo Ubuntu/Debian rode:  sudo apt install python3-venv python3-pip"
            fail(f"Não consegui criar o ambiente Python: {e}{hint}")
    want = hashlib.sha256(REQ.read_bytes()).hexdigest()
    if not MARK.exists() or MARK.read_text().strip() != want:
        say("  [2/3] Instalando as bibliotecas necessárias (precisa de internet; pode levar 1-3 minutos)...")
        cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(REQ)]
        r = subprocess.run(cmd)
        if r.returncode != 0:
            fail("A instalação das bibliotecas falhou. Verifique sua conexão com a internet e tente de novo.\n"
                 "Se estiver em rede de escola/empresa, o acesso ao PyPI (pypi.org) pode estar bloqueado.")
        MARK.write_text(want)
    ocr_req = ROOT / "requirements-ocr.txt"
    ocr_mark = VENV / ".ocr_ok"
    if ocr_req.exists():
        want_ocr = hashlib.sha256(ocr_req.read_bytes()).hexdigest()
        if not ocr_mark.exists() or ocr_mark.read_text().strip() != want_ocr:
            say("        Instalando o leitor de imagens local (opcional)...")
            r = subprocess.run([str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(ocr_req)])
            if r.returncode == 0:
                ocr_mark.write_text(want_ocr)
            else:
                say("        (não foi possível instalar o leitor de imagens; o programa funciona normalmente,\n"
                    "         mas imagens exigirão uma IA com visão. Com Python 3.12 costuma funcionar.)")
    say("  [3/3] Iniciando... o navegador vai abrir sozinho.")
    say("        Para ENCERRAR o programa, feche esta janela.\n")
    os.chdir(ROOT)
    r = subprocess.run([str(py), str(ROOT / "run.py")])
    sys.exit(r.returncode)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
