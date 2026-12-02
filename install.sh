#!/usr/bin/env bash
set -euo pipefail

# -------------------------------------------------
# 1️⃣  Detect package manager and install deps
# -------------------------------------------------
if command -v apt-get >/dev/null; then
    sudo apt-get update -y
    sudo apt-get install -y \
        curl jq pipewire python3-gi \
        libgtk-4-1 libgtk4-layer-shell0 \
        ydotool wtype git
elif command -v dnf> /dev/null; then
    sudo dnf install -y curl jq pipewire-utils python3-gi \
        gtk4 layer-shell ydotool wtype git
elif command -v pacman> /dev/null; then
    sudo pacman -Sy --needed curl jq pipewire python-gobject \
        gtk4 gtk4-layer-shell ydotool wtype git
else
    echo "Unsupported package manager – please install the deps manually:"
    echo "  curl, jq, pw‑record, python3‑gi, GTK 4, gtk4‑layer‑shell, ydotool (or wtype), git"
    exit 1
fi

# -------------------------------------------------
# 2️⃣  Clone / update the repo
# -------------------------------------------------
REPO_DIR="${QIRO_REPO_DIR:-$HOME/qiro}"
if [[ -d "$REPO_DIR/.git" ]]; then
    git -C "$REPO_DIR" pull --ff-only
else
    git clone https://github.com/YOUR_ORG/qiro.git "$REPO_DIR"
fi

# -------------------------------------------------
# 3️⃣  Symlink the binaries
# -------------------------------------------------
mkdir -p "$HOME/.local/bin"
ln -sfn "$REPO_DIR/bin/qiro"     "$HOME/.local/bin/qiro"
ln -sfn "$REPO_DIR/bin/qiro-gui" "$HOME/.local/bin/qiro-gui"

# Ensure the directory is on PATH (add once if not present)
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    export PATH="$HOME/.local/bin:$PATH"
fi

# -------------------------------------------------
# 4️⃣  Groq API key (prompt once)
# -------------------------------------------------
CONFIG_DIR="$HOME/.config/qiro"
mkdir -p "$CONFIG_DIR"
CONF="$CONFIG_DIR/config"

if [[ -z "${GROQ_API_KEY:-}" && ! -f "$CONF" ]]; then
    read -rp "Groq API key (starts with sk-): " -s K
    echo
    printf 'GROQ_API_KEY=%s\n' "$K" > "$CONF"
    chmod 600 "$CONF"
fi
export GROQ_API_KEY="${GROQ_API_KEY:-$(grep -o 'GROQ_API_KEY=[^[:space:]]*' "$CONF" 2>/dev/null | cut -d= -f2)}"

# -------------------------------------------------
# 5️⃣  (Optional) Add Hyprland hotkey
# -------------------------------------------------
HYPR_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.conf"
if [[ -f "$HYPR_CONF" ]]; then
    # Append the toggle line if it isn't already there
    if ! grep -q 'bind = \$mainMod ALT, W, exec, ~/.local/bin/qiro-gui toggle' "$HYPR_CONF"; then
        cat >> "$HYPR_CONF" <<'EOF'

# qiro dictation toggle
bind = \$mainMod ALT, W, exec, ~/.local/bin/qiro-gui toggle
EOF
        echo "✅ Hyprland hotkey added – reload with: hyprctl reload"
    fi
fi

# -------------------------------------------------
# 6️⃣  Finished
# -------------------------------------------------
echo "🎉 qiro is installed!"
echo "   • Binaries:  ~/.local/bin/qiro   and   ~/.local/bin/qiro-gui"
echo "   • Config:    $CONF  (contains your Groq key)"
echo "   • Shortcut:  Super+Alt+W (toggle the floating icon)"
echo "   • CLI usage: qiro                # toggle recording"
echo "                 qiro-gui show    # force show the widget"
echo "                 qiro-gui hide    # hide / cancel"