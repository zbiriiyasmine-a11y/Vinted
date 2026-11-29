@echo off
rem Double-clique sur ce fichier pour lancer l'agent Vinted (Windows).
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>nul && (set "SYS=py -3") || (set "SYS=python")
%SYS% --version >nul 2>nul || (
  echo Python 3 est introuvable. Installe-le depuis https://www.python.org/downloads/
  echo en cochant "Add python.exe to PATH", puis relance.
  pause & exit /b 1
)

if not exist .venv (
  echo Premiere utilisation : installation, une minute environ...
  %SYS% -m venv .venv || (echo L'installation a echoue. & pause & exit /b 1)
  .venv\Scripts\python -m pip install -q -r requirements.txt || (echo L'installation a echoue. & pause & exit /b 1)
)
if not exist config.toml copy config.example.toml config.toml >nul
set "PY=.venv\Scripts\python"
set PYTHONIOENCODING=utf-8

:menu
echo.
echo === Agent Vinted ===
echo 1) Verifier la connexion a Vinted (a faire en premier)
echo 2) Lancer l'etude de marche (laisser tourner 3 a 7 jours)
echo 3) Voir le rapport de l'etude de marche
echo 4) Chercher les bonnes affaires maintenant
echo 5) Surveiller les bonnes affaires en continu
echo 6) Modifier la configuration
echo 0) Quitter
set /p choix=Ton choix : 
if "%choix%"=="1" %PY% -m vinted_agent diagnostic
if "%choix%"=="2" %PY% -m vinted_agent etude --watch
if "%choix%"=="3" %PY% -m vinted_agent etude --rapport && start "" rapports\etude-marche.html
if "%choix%"=="4" %PY% -m vinted_agent scan && start "" rapports\dernier-rapport.html
if "%choix%"=="5" %PY% -m vinted_agent watch
if "%choix%"=="6" notepad config.toml
if "%choix%"=="0" exit /b 0
goto menu
