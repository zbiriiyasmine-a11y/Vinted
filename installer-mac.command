#!/bin/bash
# Installe l'agent Vinted et crée l'app « Agent Vinted » dans ton dossier Applications.
# À lancer une seule fois (et à nouveau après une mise à jour de l'agent).
set -e
cd "$(dirname "$0")"
SRC="$(pwd)"
# L'agent est copié dans ton dossier personnel : macOS bloque l'accès des apps aux dossiers
# Téléchargements, Documents et Bureau, ce qui empêcherait l'app de démarrer.
DIR="$HOME/Agent Vinted"
APP="$HOME/Applications/Agent Vinted.app"

echo "=== Installation de l'agent Vinted ==="

# 1. Python 3.11 ou plus récent
PY=""
for candidate in /Library/Frameworks/Python.framework/Versions/3.1[1-9]/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY="$candidate"; break
  fi
done
if [ -z "$PY" ]; then
  echo ""
  echo "Python 3.11 ou plus récent est nécessaire."
  echo "Installe-le depuis https://www.python.org/downloads/ (bouton « Download Python »), puis relance ce script."
  open "https://www.python.org/downloads/" 2>/dev/null || true
  read -r -p "Appuie sur Entrée pour fermer..."
  exit 1
fi
echo "Python trouvé : $("$PY" --version)"

# 2. Copie de l'agent dans ~/Agent Vinted (tes données déjà collectées sont conservées)
echo "Copie de l'agent dans : $DIR"
mkdir -p "$DIR"
if [ "$SRC" != "$DIR" ]; then
  rm -rf "$DIR/vinted_agent" "$DIR/assets"
  for item in vinted_agent assets requirements.txt README.md installer-mac.command config.example.toml; do
    if [ -e "$SRC/$item" ]; then cp -R "$SRC/$item" "$DIR/"; fi
  done
fi
xattr -dr com.apple.quarantine "$DIR" 2>/dev/null || true
cd "$DIR"

# 3. Environnement et dépendances
echo "Installation des composants (une minute environ)..."
if [ -d .venv ] && ! .venv/bin/python -c 'import sys' >/dev/null 2>&1; then rm -rf .venv; fi
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q --upgrade pip >/dev/null 2>&1 || true
.venv/bin/python -m pip install -q -r requirements.txt
mkdir -p donnees

# 4. Création de l'app
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Agent Vinted</string>
  <key>CFBundleDisplayName</key><string>Agent Vinted</string>
  <key>CFBundleIdentifier</key><string>local.agent-vinted</string>
  <key>CFBundleExecutable</key><string>AgentVinted</string>
  <key>CFBundleIconFile</key><string>icone</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>2.1</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST

{
  echo '#!/bin/bash'
  printf 'DIR=%q\n' "$DIR"
  cat <<'LAUNCH'
URL="http://localhost:8765"
LOG="$DIR/donnees/app.log"
alert() {
  /usr/bin/osascript -e "display alert \"Agent Vinted\" message \"$1\" as critical" >/dev/null 2>&1
}
# Déjà ouvert : on affiche simplement l'interface.
if /usr/bin/curl -sf -m 2 "$URL/api/status" >/dev/null 2>&1; then
  /usr/bin/open "$URL"; exit 0
fi
if ! cd "$DIR" 2>/dev/null || [ ! -x "$DIR/.venv/bin/python" ]; then
  alert "Impossible d’accéder au dossier de l’agent ($DIR). Relance installer-mac.command."
  exit 1
fi
mkdir -p donnees
echo "--- Démarrage $(date) ---" >> "$LOG"
# caffeinate : le Mac ne se met pas en veille tant que l'agent tourne.
/usr/bin/caffeinate -i "$DIR/.venv/bin/python" -m vinted_agent.app --no-browser >> "$LOG" 2>&1 &
PID=$!
for i in $(seq 1 40); do
  sleep 0.5
  if ! kill -0 "$PID" 2>/dev/null; then break; fi
  if /usr/bin/curl -sf -m 1 "$URL/api/status" >/dev/null 2>&1; then
    /usr/bin/open "$URL"
    # macOS ferme tout ce que l'app a lancé quand elle se termine : l'app reste donc ouverte,
    # en arrière-plan (sans icône dans le Dock), tant que l'agent tourne.
    wait "$PID"
    echo "--- Arrêt $(date) ---" >> "$LOG"
    exit 0
  fi
done
alert "L’agent n’a pas pu démarrer. Le journal d’erreurs va s’ouvrir : envoie son contenu pour obtenir de l’aide."
/usr/bin/open -e "$LOG"
exit 1
LAUNCH
} > "$APP/Contents/MacOS/AgentVinted"
chmod +x "$APP/Contents/MacOS/AgentVinted"

# 5. Icône (facultative : l'app fonctionne sans)
TMP="$(mktemp -d)"
if qlmanage -t -s 1024 -o "$TMP" assets/icone.svg >/dev/null 2>&1 && [ -f "$TMP/icone.svg.png" ]; then
  mkdir -p "$TMP/icone.iconset"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$TMP/icone.svg.png" --out "$TMP/icone.iconset/icon_${s}x${s}.png" >/dev/null 2>&1 || true
    sips -z $((s*2)) $((s*2)) "$TMP/icone.svg.png" --out "$TMP/icone.iconset/icon_${s}x${s}@2x.png" >/dev/null 2>&1 || true
  done
  iconutil -c icns "$TMP/icone.iconset" -o "$APP/Contents/Resources/icone.icns" 2>/dev/null || true
fi
rm -rf "$TMP"
touch "$APP"

echo ""
echo "Installation terminée."
echo "L'agent est installé dans : $DIR"
echo "L'app « Agent Vinted » est dans ton dossier Applications (ton dossier personnel > Applications)."
echo "Tu peux supprimer le dossier téléchargé et le ZIP."
echo "Astuce : fais-la glisser dans le Dock pour l'avoir toujours sous la main."
echo ""
echo "Ouverture de l'agent..."
open "$APP"
sleep 2
open -R "$APP" 2>/dev/null || true
