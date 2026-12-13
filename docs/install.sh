#!/usr/bin/env bash
# Claude Pet web installer.
#
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash -s -- --no-autostart
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash -s -- --uninstall
#
# Downloads the app to ~/.local/share/claude-pet, adds hooks for every coding
# agent it finds (Claude Code, Codex, Antigravity, Hermes), an app-menu entry and
# autostart, then starts the pet. Never uses sudo.
set -euo pipefail

BASE="${CLAUDE_PET_URL:-https://pet.palmtree.technology}"
DEST="${CLAUDE_PET_HOME:-$HOME/.local/share/claude-pet}"
FILES=(claude_pet.py install_hooks.py install.sh images/codex.svg images/antigravity.png images/hermes.svg)

start=1
uninstall=0
pass=()
for arg in "$@"; do
  case "$arg" in
    --no-start) start=0 ;;
    --uninstall) uninstall=1 ;;
    --no-autostart) pass+=("$arg") ;;
    -h|--help) sed -n '2,11p' "$0" 2>/dev/null || true; exit 0 ;;
    *) echo "Unknown option: $arg (use --no-autostart, --no-start or --uninstall)" >&2; exit 2 ;;
  esac
done

say() { printf '\033[1m%s\033[0m\n' "$*"; }

if (( uninstall )); then
  if [[ -x "$DEST/install.sh" ]]; then
    bash "$DEST/install.sh" --uninstall
  fi
  rm -rf "$DEST"
  say "Claude Pet removed."
  exit 0
fi

# ---- requirements --------------------------------------------------------
missing=()
command -v python3 >/dev/null || missing+=(python3)
command -v curl >/dev/null || missing+=(curl)
if command -v python3 >/dev/null && ! python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_foreign("cairo")' 2>/dev/null; then
  missing+=(python3-gi python3-gi-cairo gir1.2-gtk-3.0)
fi
if (( ${#missing[@]} )); then
  echo "Claude Pet needs a few system packages first. On Debian, Ubuntu or Mint:" >&2
  echo "  sudo apt install ${missing[*]} gir1.2-wnck-3.0" >&2
  echo "Then run this installer again." >&2
  exit 1
fi
if [[ "${XDG_SESSION_TYPE:-x11}" == "wayland" ]]; then
  echo "Note: Claude Pet needs an X11 session. Under Wayland the island can't stay on top or click through." >&2
fi
if ! python3 -c 'import gi; gi.require_version("Wnck","3.0")' 2>/dev/null; then
  echo "Tip: install gir1.2-wnck-3.0 so the pet can land on top of your windows." >&2
fi

# ---- download ------------------------------------------------------------
say "Downloading Claude Pet to $DEST"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/images"
for f in "${FILES[@]}"; do
  curl -fsSL "$BASE/app/$f" -o "$tmp/$f"
done
python3 -m py_compile "$tmp/claude_pet.py" "$tmp/install_hooks.py"   # refuse a broken download
rm -rf "$tmp/__pycache__"
mkdir -p "$DEST/images"
for f in "${FILES[@]}"; do
  mv -f "$tmp/$f" "$DEST/$f"
done
chmod +x "$DEST/claude_pet.py" "$DEST/install.sh"

# ---- hooks, menu entry, autostart ------------------------------------------
CLAUDE_PET_FROM_WEB=1 bash "$DEST/install.sh" "${pass[@]+"${pass[@]}"}"

# ---- (re)start -----------------------------------------------------------
if (( start )); then
  pkill -f "python3 $DEST/claude_pet.py" 2>/dev/null || true
  sleep 0.5
  setsid nohup python3 "$DEST/claude_pet.py" >/dev/null 2>&1 < /dev/null &
  say "Claude Pet is running. Look at the top of your screen."
fi
