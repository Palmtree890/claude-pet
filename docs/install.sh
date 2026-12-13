#!/usr/bin/env bash
# Claude Pet web installer.
#
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash -s -- --no-autostart
#   curl -fsSL https://pet.palmtree.technology/install.sh | bash -s -- --uninstall
#
# Downloads the app to ~/.local/share/claude-pet, adds hooks for every coding
# agent it finds (Claude Code, Codex, Antigravity, Hermes), an app-menu entry and
# autostart, then starts the pet.
#
# If system packages are missing (Python GTK bindings, Wnck), it shows the exact
# package-manager command and asks before running it with sudo. That is the only
# thing it ever uses sudo for. Options:
#   --yes        install missing packages without asking
#   --no-deps    never install packages; just say what's missing
#   --no-start   don't start the pet afterwards
# Supported package managers: apt, dnf, pacman, zypper (override with CLAUDE_PET_PM).
set -euo pipefail

BASE="${CLAUDE_PET_URL:-https://pet.palmtree.technology}"
DEST="${CLAUDE_PET_HOME:-$HOME/.local/share/claude-pet}"
FILES=(claude_pet.py install_hooks.py install.sh images/codex.svg images/antigravity.png images/hermes.svg)

start=1
uninstall=0
deps=1
assume_yes=0
pass=()
for arg in "$@"; do
  case "$arg" in
    --no-start) start=0 ;;
    --uninstall) uninstall=1 ;;
    --no-deps) deps=0 ;;
    -y|--yes) assume_yes=1 ;;
    --no-autostart) pass+=("$arg") ;;
    -h|--help) echo "Options: --yes  --no-deps  --no-autostart  --no-start  --uninstall"; exit 0 ;;
    *) echo "Unknown option: $arg (try --yes, --no-deps, --no-autostart, --no-start or --uninstall)" >&2; exit 2 ;;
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
have_gtk()  { command -v python3 >/dev/null && python3 -c 'import gi; gi.require_version("Gtk","3.0"); gi.require_foreign("cairo")' 2>/dev/null; }
have_wnck() { command -v python3 >/dev/null && python3 -c 'import gi; gi.require_version("Wnck","3.0")' 2>/dev/null; }

pm="${CLAUDE_PET_PM:-}"
if [[ -z "$pm" ]]; then
  for candidate in apt-get dnf pacman zypper; do
    if command -v "$candidate" >/dev/null; then pm="$candidate"; break; fi
  done
fi
case "$pm" in
  apt|apt-get) pm=apt-get
               core_pkgs="python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 curl"; wnck_pkgs="gir1.2-wnck-3.0" ;;
  dnf)         core_pkgs="python3 python3-gobject python3-cairo gtk3 curl";          wnck_pkgs="libwnck3" ;;
  pacman)      core_pkgs="python python-gobject python-cairo gtk3 curl";             wnck_pkgs="libwnck3" ;;
  zypper)      core_pkgs="python3 python3-gobject python3-gobject-cairo typelib-1_0-Gtk-3_0 curl"
               wnck_pkgs="typelib-1_0-Wnck-3_0" ;;
  *)           pm="" ;;
esac

sudo_cmd=()
(( EUID == 0 )) || sudo_cmd=(sudo)

pkg_command() {   # the exact command we'd run, as text
  local pkgs="$1"
  case "$pm" in
    apt-get) echo "${sudo_cmd[*]:+${sudo_cmd[*]} }apt-get install -y $pkgs" ;;
    dnf)     echo "${sudo_cmd[*]:+${sudo_cmd[*]} }dnf install -y $pkgs" ;;
    pacman)  echo "${sudo_cmd[*]:+${sudo_cmd[*]} }pacman -S --needed --noconfirm $pkgs" ;;
    zypper)  echo "${sudo_cmd[*]:+${sudo_cmd[*]} }zypper --non-interactive install $pkgs" ;;
  esac
}

run_install() {
  local pkgs="$1"
  # shellcheck disable=SC2086
  case "$pm" in
    apt-get) "${sudo_cmd[@]}" apt-get install -y $pkgs \
               || { "${sudo_cmd[@]}" apt-get update && "${sudo_cmd[@]}" apt-get install -y $pkgs; } ;;
    dnf)     "${sudo_cmd[@]}" dnf install -y $pkgs ;;
    pacman)  "${sudo_cmd[@]}" pacman -S --needed --noconfirm $pkgs ;;
    zypper)  "${sudo_cmd[@]}" zypper --non-interactive install $pkgs ;;
  esac
}

# Ask a yes/no question on the keyboard. The script itself arrives on stdin
# (curl | bash), so read the answer from /dev/tty. No terminal means "no".
ask() {
  (( assume_yes )) && return 0
  if ! { exec 3</dev/tty; } 2>/dev/null; then return 1; fi
  local reply
  printf '%s [Y/n] ' "$1" > /dev/tty
  read -r reply <&3 || reply=n
  exec 3<&-
  [[ -z "$reply" || "$reply" =~ ^[Yy] ]]
}

has_tty() { { exec 3</dev/tty; } 2>/dev/null && exec 3<&-; }
# offer to install only when we can: packages allowed, a known package manager,
# sudo (or root), and someone at the keyboard to say yes (or --yes)
can_install() {
  (( deps )) && [[ -n "$pm" ]] && { (( EUID == 0 )) || command -v sudo >/dev/null; } \
    && { (( assume_yes )) || has_tty; }
}

if ! have_gtk; then
  if can_install; then
    echo "Claude Pet needs Python's GTK bindings, which aren't installed. This command adds them:"
    echo "  $(pkg_command "$core_pkgs")"
    if ask "Install them now?"; then
      run_install "$core_pkgs" || true
    fi
  fi
  if ! have_gtk; then
    echo "Claude Pet can't run until Python's GTK bindings are installed." >&2
    if [[ -n "$pm" ]]; then
      echo "Install them with:  $(pkg_command "$core_pkgs")" >&2
    else
      echo "Install python3, PyGObject (with cairo support), GTK 3 and curl with your package manager." >&2
    fi
    echo "Then run this installer again." >&2
    exit 1
  fi
fi

if ! have_wnck; then
  if can_install; then
    echo "Optional: Wnck lets the pet land on top of your windows and walk along them."
    echo "  $(pkg_command "$wnck_pkgs")"
    if ask "Install it now?"; then
      run_install "$wnck_pkgs" || echo "Couldn't install Wnck. The pet still works; it just stays off your windows." >&2
    fi
  fi
  have_wnck || echo "Tip: without Wnck the pet can't land on windows${pm:+. Install it with:  $(pkg_command "$wnck_pkgs")}" >&2
fi

if [[ "${XDG_SESSION_TYPE:-x11}" == "wayland" ]]; then
  echo "Note: Claude Pet needs an X11 session. Under Wayland the island can't stay on top or click through." >&2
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
