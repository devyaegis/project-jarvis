#!/usr/bin/env bash
# Adds Jarvis to Linux like any other app (KDE, GNOME, …), for the current user: "Jarvis" in the app menu with its
# icon (search for it, pin it to the taskbar), "Jarvis (terminal)", "AI On/Off", and the jarvis-app command.
# install.sh runs this for you. Run it again after moving this folder.
#   ./make-shortcuts.sh            add or update
#   ./make-shortcuts.sh --remove   take them away again (your data and settings stay)
set -euo pipefail
REPO="$(cd "$(dirname "$0")" && pwd)"
PROJECTS_DIR="${PROJECTS_DIR:-$(dirname "$REPO")}"
APPS="$HOME/.local/share/applications"
ICONS="$HOME/.local/share/icons/hicolor"
BIN="$HOME/.local/bin"

refresh() {
  update-desktop-database "$APPS" 2>/dev/null || true
  gtk-update-icon-cache -q "$ICONS" 2>/dev/null || true
  command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 --noincremental >/dev/null 2>&1 || true   # KDE's app menu
}

if [[ "${1:-}" == "--remove" ]]; then
  rm -f "$APPS/jarvis-app.desktop" "$APPS/jarvis.desktop" "$APPS/jarvis-toggle.desktop" "$ICONS/scalable/apps/jarvis-app.svg"
  for s in 48 128 256; do rm -f "$ICONS/${s}x${s}/apps/jarvis-app.png"; done
  grep -qs "made by make-shortcuts.sh" "$BIN/jarvis-app" && rm -f "$BIN/jarvis-app"
  refresh
  echo "Removed Jarvis from the app menu."
  exit 0
fi

mkdir -p "$APPS" "$BIN" "$ICONS/scalable/apps"
rm -f "$APPS/assistant.desktop"                      # the name before 2026-11
cp "$REPO/app/static/jarvis.svg" "$ICONS/scalable/apps/jarvis-app.svg"
for s in 48 128 256; do
  mkdir -p "$ICONS/${s}x${s}/apps"
  cp "$REPO/app/static/icons/jarvis-$s.png" "$ICONS/${s}x${s}/apps/jarvis-app.png"
done

# jarvis-app: its own window when a Python with Qt WebEngine is found (the system's, or the Adobo Suite's),
# otherwise it opens in the browser
cat > "$BIN/jarvis-app" <<EOF
#!/usr/bin/env bash
# jarvis-app: Jarvis as a desktop app (made by make-shortcuts.sh). --browser opens it in the browser.
for py in python3 "$PROJECTS_DIR/Adobo-Suite/.venv/bin/python"; do
  if command -v "\$py" >/dev/null 2>&1 && "\$py" -c "import PySide6.QtWebEngineWidgets" 2>/dev/null; then
    exec "\$py" "$REPO/app/jarvis_app.py" "\$@"
  fi
done
exec python3 "$REPO/app/jarvis_app.py" "\$@"
EOF
chmod 755 "$BIN/jarvis-app"

# StartupWMClass and the window's app id are both "jarvis-app", so the taskbar shows the window under this entry;
# SingleMainWindow tells the desktop that opening it again should show the open window (jarvis-app does that too)
cat > "$APPS/jarvis-app.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Jarvis
GenericName=AI assistant
Comment=Chat with Jarvis and Elmer, and run every tool as a form
Exec=$BIN/jarvis-app
Icon=jarvis-app
Terminal=false
Categories=Utility;Office;
Keywords=ai;assistant;chat;planner;finance;elmer;
StartupNotify=true
StartupWMClass=jarvis-app
SingleMainWindow=true
Actions=browser;

[Desktop Action browser]
Name=Open in the browser
Exec=$BIN/jarvis-app --browser
EOF
cat > "$APPS/jarvis.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Jarvis (terminal)
Comment=Local AI assistant in a terminal
Exec=konsole --hide-menubar -e $BIN/ai
Icon=utilities-terminal
Terminal=false
Categories=Utility;
EOF
# one click in the app menu: frees the GPU for games, or brings Jarvis back
cat > "$APPS/jarvis-toggle.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AI On/Off
Comment=Turn all the AI (Jarvis, Elmer, Gisa) off to free the GPU for games, or back on
Exec=$BIN/ai-power all toggle --notify
Icon=system-shutdown
Terminal=false
Categories=Utility;
Keywords=game;gpu;stop;start;
EOF
chmod +x "$APPS/jarvis-app.desktop" "$APPS/jarvis.desktop" "$APPS/jarvis-toggle.desktop"
refresh
echo "Ready: Jarvis is in your app menu (and jarvis-app works in the terminal)."
if ! python3 -c "import PySide6.QtWebEngineWidgets" 2>/dev/null && \
   ! "$PROJECTS_DIR/Adobo-Suite/.venv/bin/python" -c "import PySide6.QtWebEngineWidgets" 2>/dev/null; then
  echo "For its own window: sudo pacman -S pyside6 qt6-webengine (without it Jarvis opens in the browser)."
fi
