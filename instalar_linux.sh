#!/usr/bin/env bash
set -e

APP_DIR="$HOME/.local/share/organizador-local-app"
DESKTOP_FILE="$HOME/.local/share/applications/organizador-local.desktop"

echo "Instalando Organizador Local en $APP_DIR ..."
mkdir -p "$APP_DIR"

# Copiar código y recursos (sin bases de datos personales)
for f in *.py icono.png LEEME.md; do
  [ -e "$f" ] && cp -f "$f" "$APP_DIR/"
done
[ -d "mods" ] && cp -rf "mods" "$APP_DIR/"
[ -d "recetas" ] && cp -rf "recetas" "$APP_DIR/"

mkdir -p "$(dirname "$DESKTOP_FILE")"
cat << EOF > "$DESKTOP_FILE"
[Desktop Entry]
Type=Application
Name=Organizador Local
Comment=Gestor de economía, despensa y dieta
Exec=/usr/bin/python3 $APP_DIR/escritorio.py
Path=$APP_DIR
Icon=$APP_DIR/icono.png
Terminal=false
Categories=Utility;Office;
EOF

chmod +x "$DESKTOP_FILE"
update-desktop-database "$HOME/.local/share/applications/" 2>/dev/null || true

echo "Listo. Ya puedes abrir 'Organizador Local' desde el menú de aplicaciones."
