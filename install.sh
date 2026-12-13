#!/usr/bin/env bash
# Install Claude Pet: Claude Code hooks, an app-menu launcher and autostart.
#   ./install.sh            install everything
#   ./install.sh --no-autostart
#   ./install.sh --uninstall
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
APPS="$HOME/.local/share/applications"
AUTO="$HOME/.config/autostart"

if [[ "${1:-}" == "--uninstall" ]]; then
  python3 "$DIR/install_hooks.py" uninstall
  rm -f "$APPS/claude-pet.desktop" "$AUTO/claude-pet.desktop"
  pkill -f "$DIR/claude_pet.py" 2>/dev/null || true
  echo "Claude Pet uninstalled."
  exit 0
fi

python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_foreign("cairo")' 2>/dev/null || {
  echo "Missing GTK bindings. Install them with:"
  echo "  sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0"
  exit 1
}
command -v curl >/dev/null || { echo "curl is required: sudo apt install curl"; exit 1; }

chmod +x "$DIR/claude_pet.py"
python3 "$DIR/install_hooks.py" install

desktop() {
  cat <<EOF
[Desktop Entry]
Type=Application
Name=Claude Pet
Comment=A tiny Claude that reacts to Claude Code
Exec=/usr/bin/env python3 $DIR/claude_pet.py
Icon=applications-games
Terminal=false
Categories=Utility;
X-GNOME-Autostart-enabled=true
EOF
}
mkdir -p "$APPS"; desktop > "$APPS/claude-pet.desktop"
if [[ "${1:-}" != "--no-autostart" ]]; then
  mkdir -p "$AUTO"; desktop > "$AUTO/claude-pet.desktop"
  echo "Autostart enabled."
fi
[[ -n "${CLAUDE_PET_FROM_WEB:-}" ]] || echo "Done. Start it now with:  python3 $DIR/claude_pet.py &"
