@echo off
chcp 65001 >nul
title Resolvedor de Atividades com IA
cd /d "%~dp0"

REM Prefere versoes estaveis do Python (as muito novas podem nao ter as bibliotecas prontas)
for %%V in (3.12 3.13 3.11 3.10 3.9) do (
    py -%%V -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        py -%%V launcher.py
        goto :fim
    )
)
py -3 -c "import sys" >nul 2>nul
if %errorlevel%==0 (
    py -3 launcher.py
    goto :fim
)
python -c "import sys" >nul 2>nul
if %errorlevel%==0 (
    python launcher.py
    goto :fim
)

echo.
echo ================================================================
echo   O Python nao esta instalado neste computador.
echo   Abra o Prompt de Comando e digite:  py install 3.12
echo   (ou baixe em https://www.python.org/downloads/ e marque
echo    "Add python.exe to PATH"). Depois de instalar, abra este arquivo de novo.
echo ================================================================
start https://www.python.org/downloads/

:fim
echo.
pause
