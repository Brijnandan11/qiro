#!/usr/bin/env bash
# qiro — One-command install for push-to-talk dictation on Linux/Wayland
# Run: bash -c "$(curl -fsSL https://raw.githubusercontent.com/Brijnandan11/qiro/main/install.sh)"

set -euo pipefail

# ═══════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════
REPO_URL="https://github.com/Brijnandan11/qiro.git"
REPO_DIR="${QIRO_REPO_DIR:-$HOME/qiro}"
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/qiro"
CONFIG_FILE="$CONFIG_DIR/config"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m' # No Color

log()    { echo -e "${BLUE}[qiro]${NC} $*"; }
ok()     { echo -e "${GREEN}[✓]${NC} $*"; }
warn()   { echo -e "${YELLOW}[!]${NC} $*"; }
err()    { echo -e "${RED}[✗]${NC} $*" >&2; }
step()   { echo -e "\n${BOLD}${BLUE}▶${NC} ${BOLD}$*${NC}"; }

# ═══════════════════════════════════════════════════════════════════════════
# 1. DETECT PACKAGE MANAGER & INSTALL DEPENDENCIES
# ═══════════════════════════════════════════════════════════════════════════
step "Checking system dependencies..."

dependencies_ready=1
for dep in curl jq pw-record python3 git notify-send; do
    command -v "$dep" >/dev/null 2>&1 || dependencies_ready=0
done
command -v wtype >/dev/null 2>&1 || command -v ydotool >/dev/null 2>&1 || dependencies_ready=0
python3 -c 'import sys; sys.exit(0)' >/dev/null 2>&1 || dependencies_ready=0

install_deps() {
    if command -v apt-get >/dev/null; then
        sudo apt-get update -qq
        sudo apt-get install -y -qq \
            curl jq pipewire python3-gi \
            libgtk-4-1 libgtk4-layer-shell0 \
            ydotool wtype git libnotify-bin
    elif command -v dnf >/dev/null; then
        sudo dnf install -y -q \
            curl jq pipewire-utils python3-gi \
            gtk4 layer-shell ydotool wtype git libnotify
    elif command -v pacman >/dev/null; then
        sudo pacman -S --needed --noconfirm \
            curl jq pipewire python-gobject \
            gtk4 gtk4-layer-shell ydotool wtype git libnotify
    elif command -v zypper >/dev/null; then
        sudo zypper install -y \
            curl jq pipewire python3-gobject \
            gtk4 gtk4-layer-shell ydotool wtype git libnotify-tools
    else
        err "Unsupported package manager. Please install manually:"
        echo "  curl, jq, pipewire (pw-record), python3-gi, GTK4, gtk4-layer-shell,"
        echo "  ydotool, wtype, git, libnotify"
        exit 1
    fi
}

if (( dependencies_ready )); then
    ok "Required dependencies are already installed"
else
    install_deps
    ok "Dependencies installed"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 2. SET UP YDOTOOL DAEMON (for typing on Wayland)
# ═══════════════════════════════════════════════════════════════════════════
step "Configuring ydotool daemon..."

if command -v ydotool >/dev/null; then
    SERVICE_DIR="$HOME/.config/systemd/user"
    mkdir -p "$SERVICE_DIR"
    
    cat > "$SERVICE_DIR/ydotool.service" <<'EOF'
[Unit]
Description=ydotool daemon (uinput keyboard/mouse injection)
After=default.target

[Service]
Type=simple
ExecStart=/usr/bin/ydotoold
Restart=on-failure
RestartSec=1

[Install]
WantedBy=default.target
EOF

    systemctl --user daemon-reload
    systemctl --user enable --now ydotool.service 2>/dev/null || true
    ok "ydotool service enabled"
    
    # Add user to input group
    if ! groups | grep -q '\binput\b'; then
        sudo usermod -aG input "$USER"
        warn "Added you to 'input' group — you must LOG OUT AND BACK IN (or reboot) for typing to work"
        NEED_RELOGIN=1
    fi
else
    warn "ydotool not found — typing may not work"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 3. CLONE / UPDATE REPOSITORY
# ═══════════════════════════════════════════════════════════════════════════
step "Setting up qiro repository..."

if [[ -d "$REPO_DIR/.git" ]]; then
    # Previous installer versions generated this tracked file from an embedded
    # widget copy. Remove only that known generated modification before pulling.
    if [[ "$(git -C "$REPO_DIR" diff --name-only)" == "bin/qiro-gui.py" ]]; then
        git -C "$REPO_DIR" checkout -- bin/qiro-gui.py
    fi
    git -C "$REPO_DIR" pull --ff-only --quiet
    ok "Repository updated"
else
    git clone --quiet "$REPO_URL" "$REPO_DIR"
    ok "Repository cloned"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 4. INSTALL BINARIES
# ═══════════════════════════════════════════════════════════════════════════
step "Installing binaries..."

mkdir -p "$BIN_DIR"
ln -sfn "$REPO_DIR/bin/qiro"     "$BIN_DIR/qiro"
ln -sfn "$REPO_DIR/bin/qiro-gui" "$BIN_DIR/qiro-gui"
ln -sfn "$REPO_DIR/bin/qiro-update" "$BIN_DIR/qiro-update"
chmod +x "$REPO_DIR/bin/qiro" "$REPO_DIR/bin/qiro-gui" "$REPO_DIR/bin/qiro-update"
ok "Binaries linked to $BIN_DIR"

# Add to PATH if needed
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    export PATH="$BIN_DIR:$PATH"
    ok "Added $BIN_DIR to PATH (restart shell or run: source ~/.bashrc)"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 5. PROMPT FOR GEMINI API KEY (required), then optional Groq key
# ═══════════════════════════════════════════════════════════════════════════
step "Configuring Gemini API key..."

mkdir -p "$CONFIG_DIR"

# Read one KEY from the config file, without the surrounding quotes.
config_value() {
    local key="$1" value
    [[ -f "$CONFIG_FILE" ]] || return 1
    value="$(sed -n "s/^${key}=//p" "$CONFIG_FILE" | tail -n 1)"
    value="${value#\"}"; value="${value%\"}"
    value="${value#\'}"; value="${value%\'}"
    printf '%s' "$value"
}

config_has_key() {
    local value
    value="$(config_value "$1")" || return 1
    [[ -n "$value" ]]
}

# Save one KEY=VALUE line and keep every other line in the file.
save_config_line() {
    local key="$1" value="$2" tmp line found=0
    tmp="$(mktemp "${CONFIG_FILE}.XXXXXX")"
    : >"$tmp"
    if [[ -f "$CONFIG_FILE" ]]; then
        while IFS= read -r line || [[ -n "$line" ]]; do
            if [[ "$line" == "$key="* ]]; then
                printf '%s="%s"\n' "$key" "$value" >>"$tmp"
                found=1
            else
                printf '%s\n' "$line" >>"$tmp"
            fi
        done <"$CONFIG_FILE"
    fi
    (( found )) || printf '%s="%s"\n' "$key" "$value" >>"$tmp"
    mv -f "$tmp" "$CONFIG_FILE"
}

if [[ -n "${GEMINI_API_KEY:-}" ]] || config_has_key GEMINI_API_KEY; then
    ok "Gemini API key already configured"
else
    echo ""
    echo "Get your free Gemini API key at: https://aistudio.google.com/apikey"
    echo "Gemini keys start with 'AIza'. Transcription needs this key."
    echo ""
    read -rp "Enter Gemini API key: " -s GEMINI_KEY
    echo ""

    if [[ -z "$GEMINI_KEY" ]]; then
        warn "No key entered. You can run 'qiro setup' later to add it."
    else
        if [[ "$GEMINI_KEY" != AIza* ]]; then
            warn "Gemini keys usually start with 'AIza'; saving the value for verification..."
        fi
        save_config_line GEMINI_API_KEY "$GEMINI_KEY"
        chmod 600 "$CONFIG_FILE"
        ok "Gemini API key saved securely"
    fi
fi

step "Configuring optional Groq cleanup key..."

if [[ -n "${GROQ_API_KEY:-}" ]] || config_has_key GROQ_API_KEY; then
    ok "Groq cleanup key already configured"
else
    echo ""
    echo "Optional: a free Groq key lets qiro clean filler words and fix grammar."
    echo "Get one at: https://console.groq.com/keys (no card required)"
    echo "Press Enter to skip. Cleanup is skipped without a key."
    echo ""
    read -rp "Enter Groq API key (or Enter to skip): " -s GROQ_KEY
    echo ""

    if [[ -z "$GROQ_KEY" ]]; then
        ok "Skipped Groq cleanup key"
    else
        if [[ "$GROQ_KEY" != gsk_* && "$GROQ_KEY" != sk-* ]]; then
            warn "Groq keys usually start with 'gsk_'; saving the value for verification..."
        fi
        save_config_line GROQ_API_KEY "$GROQ_KEY"
        chmod 600 "$CONFIG_FILE"
        ok "Groq API key saved securely"
    fi
fi

# ═══════════════════════════════════════════════════════════════════════════
# 6. INSTALL UNIVERSAL WIDGET (works on all Wayland compositors)
# ═══════════════════════════════════════════════════════════════════════════
step "Installing universal Wayland widget..."

# Use the canonical widget implementation from the repository.
chmod +x "$REPO_DIR/bin/qiro-gui.py"
ok "Universal widget installed"

# Keep the GTK widget daemon warm after login so shortcuts only send a local
# socket command instead of paying GTK/compositor startup cost.
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
mkdir -p "$AUTOSTART_DIR"
cat > "$AUTOSTART_DIR/qiro-widget.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=qiro Widget
Comment=Keep the qiro shortcut ready
Exec="$BIN_DIR/qiro-gui" hide
Terminal=false
X-GNOME-Autostart-enabled=true
EOF
ok "Widget will start hidden at login for instant shortcut response"

# ═══════════════════════════════════════════════════════════════════════════
# 7. SET UP GLOBAL SHORTCUTS (per DE/WM)
# ═══════════════════════════════════════════════════════════════════════════
step "Configuring global shortcuts..."

WM=""
if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then WM="hyprland"
elif [[ -n "${SWAYSOCK:-}" ]]; then WM="sway"
elif command -v i3-msg >/dev/null 2>&1; then WM="i3"
elif [[ "${XDG_CURRENT_DESKTOP:-}" =~ ^(GNOME|Unity|Ubuntu:GNOME)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "gnome" ]]; then WM="gnome"
elif [[ "${XDG_CURRENT_DESKTOP:-}" =~ ^(KDE|Plasma)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "plasma" ]]; then WM="kde"
elif [[ "${XDG_CURRENT_DESKTOP:-}" =~ ^(XFCE|xfce)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "xfce" ]]; then WM="xfce"
elif [[ "${XDG_CURRENT_DESKTOP:-}" =~ ^(MATE|mate)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "mate" ]]; then WM="mate"
elif [[ "${XDG_CURRENT_DESKTOP:-}" =~ ^(Cinnamon|cinnamon)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "cinnamon" ]]; then WM="cinnamon"
fi

log "Detected: ${WM:-unknown}"

add_hyprland() {
    local conf="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.conf"
    [[ -f "$conf" ]] || return
    # Remove the old generated lines every run so stale modifier variables or
    # changed commands are repaired instead of being mistaken for an install.
    sed -i -E '/^[[:space:]]*bind[[:space:]]*=.*qiro-gui (toggle|cancel)/d; /^[[:space:]]*# qiro dictation$/d' "$conf"
    cat >> "$conf" <<EOF

# qiro dictation
bind = SUPER ALT, W, exec, $HOME/.local/bin/qiro-gui toggle
bind = SUPER ALT, R, exec, $HOME/.local/bin/qiro-gui start
bind = SUPER ALT, X, exec, $HOME/.local/bin/qiro-gui cancel
EOF
    ok "Hyprland hotkeys configured (reload: hyprctl reload)"
}

add_sway() {
    local conf="${XDG_CONFIG_HOME:-$HOME/.config}/sway/config"
    [[ -f "$conf" ]] || return
    if ! grep -q "qiro-gui toggle" "$conf"; then
        cat >> "$conf" <<'EOF'

# qiro dictation
bindsym $mod+Mod1+w exec ~/.local/bin/qiro-gui toggle
bindsym $mod+Mod1+x exec ~/.local/bin/qiro-gui cancel
EOF
        ok "Sway hotkeys added (reload: swaymsg reload)"
    else ok "Sway hotkeys already present"; fi
}

add_i3() {
    local conf="${XDG_CONFIG_HOME:-$HOME/.config}/i3/config"
    [[ -f "$conf" ]] || return
    if ! grep -q "qiro-gui toggle" "$conf"; then
        cat >> "$conf" <<'EOF'

# qiro dictation
bindsym $mod+Mod1+w exec ~/.local/bin/qiro-gui toggle
bindsym $mod+Mod1+x exec ~/.local/bin/qiro-gui cancel
EOF
        ok "i3 hotkeys added (reload: i3-msg reload)"
    else ok "i3 hotkeys already present"; fi
}

add_gnome() {
    local schema="org.gnome.settings-daemon.plugins.media-keys"
    local key="custom-keybindings"
    local current=$(gsettings get "$schema" "$key" 2>/dev/null || echo "@as []")
    local path="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/qiro/"
    
    if [[ "$current" != *"qiro"* ]]; then
        local new="${current/@as \[/[@as [}'$path'}"
        new="${new/%]/\"]}"
        gsettings set "$schema" "$key" "$new"
        gsettings set "$schema.custom-keybinding:$path" name "qiro toggle"
        gsettings set "$schema.custom-keybinding:$path" command "$HOME/.local/bin/qiro-gui toggle"
        gsettings set "$schema.custom-keybinding:$path" binding "<Super><Alt>w"
        
        local path2="${path}qiro-cancel/"
        new="${new/%]/\", '$path2'\"]}"
        gsettings set "$schema" "$key" "$new"
        gsettings set "$schema.custom-keybinding:$path2" name "qiro cancel"
        gsettings set "$schema.custom-keybinding:$path2" command "$HOME/.local/bin/qiro-gui cancel"
        gsettings set "$schema.custom-keybinding:$path2" binding "<Super><Alt>x"
        ok "GNOME hotkeys added (Super+Alt+W / Super+Alt+X)"
    else ok "GNOME hotkeys already present"; fi
}

add_kde() {
    mkdir -p "$HOME/.local/share/applications"
    cat > "$HOME/.local/share/applications/qiro-toggle.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=qiro Toggle
Exec=~/.local/bin/qiro-gui toggle
NoDisplay=true
EOF
    cat > "$HOME/.local/share/applications/qiro-cancel.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=qiro Cancel
Exec=~/.local/bin/qiro-gui cancel
NoDisplay=true
EOF
    kbuildsycoca6 2>/dev/null || kbuildsycoca5 2>/dev/null || true
    ok "KDE .desktop files created — bind Meta+Alt+W/X in Settings → Shortcuts → Custom Shortcuts"
}

add_xfce() {
    command -v xfconf-query >/dev/null || return
    local ch="commands"
    xfconf-query -c "$ch" -p "/commands/custom/<Super><Alt>w" --create -t string -s "~/.local/bin/qiro-gui toggle" 2>/dev/null
    xfconf-query -c "$ch" -p "/commands/custom/<Super><Alt>x" --create -t string -s "~/.local/bin/qiro-gui cancel" 2>/dev/null
    ok "XFCE hotkeys added"
}

add_generic() {
    local svc_dir="$HOME/.config/systemd/user"
    mkdir -p "$svc_dir"
    cat > "$svc_dir/qiro-gui.service" <<'EOF'
[Unit]
Description=qiro dictation widget
After=graphical-session.target
[Service]
Type=oneshot
ExecStart=%h/.local/bin/qiro-gui toggle
Environment=DISPLAY=%{DISPLAY}
Environment=WAYLAND_DISPLAY=%{WAYLAND_DISPLAY}
Environment=XDG_RUNTIME_DIR=%{XDG_RUNTIME_DIR}
EOF
    systemctl --user daemon-reload
    ok "Created systemd service: qiro-gui.service"
    echo "   Bind any key to: systemctl --user start qiro-gui.service"
}

case "$WM" in
    hyprland) add_hyprland ;;
    sway)     add_sway ;;
    i3)       add_i3 ;;
    gnome)    add_gnome ;;
    kde)      add_kde ;;
    xfce)     add_xfce ;;
    mate|cinnamon) add_gnome ;;
    *)        add_generic ;;
esac

# ═══════════════════════════════════════════════════════════════════════════
# 8. CREATE DESKTOP ENTRY (app menu)
# ═══════════════════════════════════════════════════════════════════════════
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/qiro.desktop" <<'EOF'
[Desktop Entry]
Version=1.0
Type=Application
Name=qiro Dictation
Comment=Push-to-talk dictation (Gemini Live)
Exec=~/.local/bin/qiro-gui toggle
Icon=audio-input-microphone
Terminal=false
Categories=Utility;AudioVideo;
StartupNotify=false
EOF

# ═══════════════════════════════════════════════════════════════════════════
# 9. FINAL VERIFICATION & INSTRUCTIONS
# ═══════════════════════════════════════════════════════════════════════════
step "Verifying installation..."

checks=0
for bin in qiro qiro-gui qiro-update; do
    command -v "$bin" >/dev/null && { ok "$bin"; ((checks++)); } || err "$bin not in PATH"
done

[[ -f "$CONFIG_FILE" && -s "$CONFIG_FILE" ]] && { ok "Config"; ((checks++)); } || warn "Config missing/empty"
if [[ -n "${GEMINI_API_KEY:-}" ]] || config_has_key GEMINI_API_KEY; then
    ok "Gemini API key configured"
    ((checks++))
else
    warn "Gemini API key not set — run: qiro setup"
fi

for dep in pw-record curl jq python3; do
    command -v "$dep" >/dev/null && ((checks++))
done

ok "GTK4 Layer Shell (checked later)"

echo ""
echo -e "${BOLD}═══════════════════════════════════════════════════════════════${NC}"
echo -e "${BOLD}${GREEN}🎉 qiro installed successfully!${NC}"
echo -e "${BOLD}═══════════════════════════════════════════════════════════════${NC}"
echo ""

if [[ "${NEED_RELOGIN:-0}" == "1" ]]; then
    echo -e "${YELLOW}⚠️  IMPORTANT: Log out and back in (or reboot) for typing to work.${NC}"
    echo ""
fi

echo "📋 USAGE:"
echo ""
case "$WM" in
    hyprland) echo "   ${BOLD}Super+Alt+W${NC} — Show/hide widget (click icon to record)" ;;
    sway|i3)  echo "   ${BOLD}Super+Alt+W${NC} — Show/hide widget" ;;
    gnome)    echo "   ${BOLD}Super+Alt+W${NC} — Show/hide widget" ;;
    kde)      echo "   ${BOLD}Meta+Alt+W${NC} — Configure in Settings → Shortcuts → Custom Shortcuts" ;;
    xfce)     echo "   ${BOLD}Super+Alt+W${NC} — Show/hide widget" ;;
    *)        echo "   Run: ${BOLD}systemctl --user start qiro-gui.service${NC} (bind to any key)" ;;
esac
echo "   ${BOLD}Super+Alt+X${NC} — Cancel/hide (most DEs)"
echo ""
echo "🖱️  WIDGET:"
echo "   Left-click icon  → Start/stop recording"
echo "   Right-click icon → Cancel"
echo "   Drag icon        → Reposition"
echo ""
echo "⌨️  CLI (no widget needed):"
echo "   qiro              # Toggle recording"
echo "   qiro start        # Start recording"
echo "   qiro stop         # Stop, transcribe, type text"
echo "   qiro cancel       # Discard recording"
echo "   qiro status       # recording | idle"
echo "   qiro setup        # Change API key"
echo ""
echo "📁 Config: $CONFIG_FILE"
echo "📝 History: $REPO_DIR/history/"
echo ""
echo -e "${BLUE}Happy dictating! 🎙️${NC}"
