@echo off
rem Double-clique sur ce fichier pour ouvrir l'agent Vinted (Windows).
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>nul && (set "SYS=py -3") || (set "SYS=python")
%SYS% --version >nul 2>nul || (
  echo Python 3.11 ou plus recent est introuvable. Installe-le depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relance.
  pause & exit /b 1
)

if not exist .venv (
  echo Premiere utilisation : installation, une minute environ...
  %SYS% -m venv .venv || (echo L'installation a echoue. & pause & exit /b 1)
)
.venv\Scripts\python -m pip install -q -r requirements.txt || (echo L'installation a echoue. & pause & exit /b 1)
set PYTHONIOENCODING=utf-8
echo L'agent Vinted s'ouvre dans ton navigateur. Laisse cette fenetre ouverte pendant la collecte.
.venv\Scripts\python -m vinted_agent.app
pause
