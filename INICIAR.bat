@echo off
chcp 65001 >nul
title Resolvedor de Atividades com IA
cd /d "%~dp0"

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
echo   1) Vou abrir a pagina de download: https://www.python.org/downloads/
echo   2) Baixe e instale. MARQUE a opcao "Add python.exe to PATH".
echo   3) Depois de instalar, de dois cliques neste arquivo de novo.
echo ================================================================
start https://www.python.org/downloads/

:fim
echo.
pause
