#!/bin/bash
# Double-clique sur ce fichier pour lancer l'agent Vinted (macOS / Linux).
cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 est introuvable. Installe-le depuis https://www.python.org/downloads/ puis relance."
  read -r -p "Appuie sur Entrée pour fermer..."; exit 1
fi

if [ ! -d .venv ]; then
  echo "Première utilisation : installation (une minute environ)..."
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || {
    echo "L'installation a échoué."; read -r -p "Appuie sur Entrée pour fermer..."; exit 1; }
fi
[ -f config.toml ] || cp config.example.toml config.toml

PY=.venv/bin/python
# Empêche la mise en veille du Mac pendant l'étude et la surveillance (tant que la fenêtre est ouverte).
AWAKE=""
command -v caffeinate >/dev/null 2>&1 && AWAKE="caffeinate -i"
while true; do
  echo ""
  echo "=== Agent Vinted ==="
  echo "1) Vérifier la connexion à Vinted (à faire en premier)"
  echo "2) Lancer l'étude de marché (laisser tourner 3 à 7 jours)"
  echo "3) Voir le rapport de l'étude de marché"
  echo "4) Chercher les bonnes affaires maintenant"
  echo "5) Surveiller les bonnes affaires en continu"
  echo "6) Modifier la configuration"
  echo "0) Quitter"
  read -r -p "Ton choix : " choix
  case "$choix" in
    1) $PY -m vinted_agent diagnostic ;;
    2) $AWAKE $PY -m vinted_agent etude --watch ;;
    3) $PY -m vinted_agent etude --rapport && open rapports/etude-marche.html 2>/dev/null ;;
    4) $PY -m vinted_agent scan && open rapports/dernier-rapport.html 2>/dev/null ;;
    5) $AWAKE $PY -m vinted_agent watch ;;
    6) open -e config.toml 2>/dev/null || ${EDITOR:-nano} config.toml ;;
    0) exit 0 ;;
  esac
done
