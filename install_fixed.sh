#!/usr/bin/env bash
# qiro — one-command install with universal shortcut support
# Fixed version: corrects repo URL, adds hotkeys for ALL major DEs/WMs

set -euo pipefail

# ═══════════════════════════════════════════════════════════════════════════
# 1️⃣  Detect package manager and install deps
# ═══════════════════════════════════════════════════════════════════════════
echo "📦 Installing dependencies..."

dependencies_ready=1
for dep in curl jq pw-record python3 git notify-send; do
    command -v "$dep" >/dev/null 2>&1 || dependencies_ready=0
done
command -v wtype >/dev/null 2>&1 || command -v ydotool >/dev/null 2>&1 || dependencies_ready=0
python3 -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Gtk4LayerShell", "1.0"); from gi.repository import Gtk, Gtk4LayerShell' \
    >/dev/null 2>&1 || dependencies_ready=0

if (( dependencies_ready )); then
    echo "✅ Required dependencies are already installed"
elif command -v apt-get >/dev/null; then
    sudo apt-get update -y
    sudo apt-get install -y \
        curl jq pipewire python3-gi \
        libgtk-4-1 libgtk4-layer-shell0 \
        ydotool wtype git \
        libnotify-bin  # for notify-send
elif command -v dnf >/dev/null; then
    sudo dnf install -y curl jq pipewire-utils python3-gi \
        gtk4 layer-shell ydotool wtype git \
        libnotify
elif command -v pacman >/dev/null; then
    sudo pacman -S --needed curl jq pipewire python-gobject \
        gtk4 gtk4-layer-shell ydotool wtype git \
        libnotify
elif command -v zypper >/dev/null; then
    sudo zypper install -y curl jq pipewire python3-gobject \
        gtk4 gtk4-layer-shell ydotool wtype git \
        libnotify-tools
else
    echo "❌ Unsupported package manager – please install deps manually:"
    echo "  curl, jq, pw-record, python3-gi, GTK 4, gtk4-layer-shell, ydotool (or wtype), git, libnotify"
    exit 1
fi

# ═══════════════════════════════════════════════════════════════════════════
# 2️⃣  Enable ydotool daemon (needed for typing on Wayland)
# ═══════════════════════════════════════════════════════════════════════════
if command -v ydotool >/dev/null; then
    # Create systemd user service for ydotool if it doesn't exist
    YDOTOOL_SERVICE="$HOME/.config/systemd/user/ydotool.service"
    mkdir -p "$(dirname "$YDOTOOL_SERVICE")"
    if [[ ! -f "$YDOTOOL_SERVICE" ]]; then
        cat > "$YDOTOOL_SERVICE" <<'EOF'
[Unit]
Description=ydotool daemon
After=default.target

[Service]
Type=simple
ExecStart=/usr/bin/ydotoold
Restart=on-failure

[Install]
WantedBy=default.target
EOF
        systemctl --user daemon-reload
        systemctl --user enable --now ydotool.service 2>/dev/null || true
        echo "✅ ydotool service enabled"
    fi
    
    # Add user to input group for ydotool access
    if ! groups | grep -q '\binput\b'; then
        sudo usermod -aG input "$USER"
        echo "⚠️  Added $USER to 'input' group — you may need to log out and back in"
    fi
fi

# ═══════════════════════════════════════════════════════════════════════════
# 3️⃣  Clone / update the repo (FIXED: uses correct GitHub URL)
# ═══════════════════════════════════════════════════════════════════════════
REPO_DIR="${QIRO_REPO_DIR:-$HOME/qiro}"
if [[ -d "$REPO_DIR/.git" ]]; then
    echo "🔄 Updating existing repo..."
    git -C "$REPO_DIR" pull --ff-only
else
    echo "⬇️  Cloning qiro..."
    git clone https://github.com/Brijnandan11/qiro.git "$REPO_DIR"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 4️⃣  Symlink the binaries
# ═══════════════════════════════════════════════════════════════════════════
mkdir -p "$HOME/.local/bin"
ln -sfn "$REPO_DIR/bin/qiro"     "$HOME/.local/bin/qiro"
ln -sfn "$REPO_DIR/bin/qiro-gui" "$HOME/.local/bin/qiro-gui"
ln -sfn "$REPO_DIR/bin/qiro-update" "$HOME/.local/bin/qiro-update"

# Ensure ~/.local/bin is on PATH
if [[ ":$PATH:" != *":$HOME/.local/bin:"* ]]; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    export PATH="$HOME/.local/bin:$PATH"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 5️⃣  Groq API key (prompt once if not set)
# ═══════════════════════════════════════════════════════════════════════════
CONFIG_DIR="$HOME/.config/qiro"
mkdir -p "$CONFIG_DIR"
CONF="$CONFIG_DIR/config"

config_has_groq_key() {
    local value
    [[ -f "$CONF" ]] || return 1
    value="$(sed -n 's/^GROQ_API_KEY=//p' "$CONF" | tail -n 1)"
    value="${value#\"}"; value="${value%\"}"
    value="${value#\'}"; value="${value%\'}"
    [[ "$value" == gsk_* || "$value" == sk-* ]]
}

if [[ -z "${GROQ_API_KEY:-}" ]] && ! config_has_groq_key; then
    read -rp "Groq API key (starts with gsk_): " -s K
    echo
    if [[ "$K" != gsk_* && "$K" != sk-* ]]; then
        echo "❌ Groq API keys should start with gsk_"
        exit 1
    fi
    printf 'GROQ_API_KEY=%s\n' "$K" > "$CONF"
    chmod 600 "$CONF"
    echo "✅ API key saved"
fi

# Export for immediate use
if [[ -z "${GROQ_API_KEY:-}" ]]; then
    GROQ_API_KEY="$(sed -n 's/^GROQ_API_KEY=//p' "$CONF" | tail -n 1)"
    GROQ_API_KEY="${GROQ_API_KEY#\"}"; GROQ_API_KEY="${GROQ_API_KEY%\"}"
    GROQ_API_KEY="${GROQ_API_KEY#\'}"; GROQ_API_KEY="${GROQ_API_KEY%\'}"
    export GROQ_API_KEY
fi

# ═══════════════════════════════════════════════════════════════════════════
# 6️⃣  Add shortcut keys for ALL major DEs/WMs
# ═══════════════════════════════════════════════════════════════════════════
echo "⌨️  Setting up global shortcuts..."

# Detect desktop environment / window manager
DE="${XDG_CURRENT_DESKTOP:-}"
WM=""
if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
    WM="hyprland"
elif [[ -n "${SWAYSOCK:-}" ]]; then
    WM="sway"
elif command -v i3-msg >/dev/null && [[ -n "${I3SOCK:-}" || -S /run/user/$(id -u)/i3/ipc.sock ]]; then
    WM="i3"
elif [[ "$DE" =~ ^(GNOME|Unity|Ubuntu:GNOME)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "gnome" ]]; then
    WM="gnome"
elif [[ "$DE" =~ ^(KDE|Plasma)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "plasma" ]]; then
    WM="kde"
elif [[ "$DE" =~ ^(XFCE|xfce)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "xfce" ]]; then
    WM="xfce"
elif [[ "$DE" =~ ^(MATE|mate)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "mate" ]]; then
    WM="mate"
elif [[ "$DE" =~ ^(Cinnamon|cinnamon)$ ]] || [[ "${XDG_SESSION_DESKTOP:-}" == "cinnamon" ]]; then
    WM="cinnamon"
elif [[ -n "${WAYLAND_DISPLAY:-}" ]] && command -v swaymsg >/dev/null; then
    WM="sway"
fi

echo "   Detected: ${WM:-unknown} (DE: ${DE:-unknown})"

# Helper: add keybinding for Hyprland
add_hyprland() {
    HYPR_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.conf"
    if [[ -f "$HYPR_CONF" ]]; then
        if ! grep -q 'qiro-gui toggle' "$HYPR_CONF"; then
            cat >> "$HYPR_CONF" <<'EOF'

# qiro dictation toggle (Super+Alt+W)
bind = $mainMod ALT, W, exec, ~/.local/bin/qiro-gui toggle
# qiro dictation cancel (Super+Alt+X)
bind = $mainMod ALT, X, exec, ~/.local/bin/qiro-gui cancel
EOF
            echo "✅ Hyprland hotkeys added — reload with: hyprctl reload"
        else
            echo "✅ Hyprland hotkeys already present"
        fi
    fi
}

# Helper: add keybinding for Sway
add_sway() {
    SWAY_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/sway/config"
    if [[ -f "$SWAY_CONF" ]]; then
        if ! grep -q 'qiro-gui toggle' "$SWAY_CONF"; then
            cat >> "$SWAY_CONF" <<'EOF'

# qiro dictation toggle (Super+Alt+W)
bindsym $mod+Mod1+w exec ~/.local/bin/qiro-gui toggle
# qiro dictation cancel (Super+Alt+X)
bindsym $mod+Mod1+x exec ~/.local/bin/qiro-gui cancel
EOF
            echo "✅ Sway hotkeys added — reload with: swaymsg reload"
        else
            echo "✅ Sway hotkeys already present"
        fi
    fi
}

# Helper: add keybinding for i3
add_i3() {
    I3_CONF="${XDG_CONFIG_HOME:-$HOME/.config}/i3/config"
    if [[ -f "$I3_CONF" ]]; then
        if ! grep -q 'qiro-gui toggle' "$I3_CONF"; then
            cat >> "$I3_CONF" <<'EOF'

# qiro dictation toggle (Super+Alt+W)
bindsym $mod+Mod1+w exec ~/.local/bin/qiro-gui toggle
# qiro dictation cancel (Super+Alt+X)
bindsym $mod+Mod1+x exec ~/.local/bin/qiro-gui cancel
EOF
            echo "✅ i3 hotkeys added — reload with: i3-msg reload"
        else
            echo "✅ i3 hotkeys already present"
        fi
    fi
}

# Helper: add keybinding for GNOME (using gsettings)
add_gnome() {
    # Custom keybinding for Super+Alt+W
    SCHEMA="org.gnome.settings-daemon.plugins.media-keys"
    KEY="custom-keybindings"
    
    # Get current list
    CURRENT=$(gsettings get "$SCHEMA" "$KEY" 2>/dev/null || echo "@as []")
    
    # Create unique path for our binding
    BINDING_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/qiro/"
    
    # Check if already exists
    if [[ "$CURRENT" != *"qiro"* ]]; then
        # Add to list
        if [[ "$CURRENT" == "@as []" ]]; then
            NEW_LIST="['$BINDING_PATH']"
        else
            NEW_LIST="${CURRENT%]}$(printf ", '%s']" "$BINDING_PATH")"
        fi
        gsettings set "$SCHEMA" "$KEY" "$NEW_LIST"
        
        # Set the binding properties
        gsettings set "$SCHEMA.custom-keybinding:$BINDING_PATH" name "qiro dictation toggle"
        gsettings set "$SCHEMA.custom-keybinding:$BINDING_PATH" command "~/.local/bin/qiro-gui toggle"
        gsettings set "$SCHEMA.custom-keybinding:$BINDING_PATH" binding "<Super><Alt>w"
        
        # Cancel binding (Super+Alt+X)
        CANCEL_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/qiro-cancel/"
        NEW_LIST2="${NEW_LIST%]}$(printf ", '%s']" "$CANCEL_PATH")"
        gsettings set "$SCHEMA" "$KEY" "$NEW_LIST2"
        gsettings set "$SCHEMA.custom-keybinding:$CANCEL_PATH" name "qiro dictation cancel"
        gsettings set "$SCHEMA.custom-keybinding:$CANCEL_PATH" command "~/.local/bin/qiro-gui cancel"
        gsettings set "$SCHEMA.custom-keybinding:$CANCEL_PATH" binding "<Super><Alt>x"
        
        echo "✅ GNOME hotkeys added (Super+Alt+W to toggle, Super+Alt+X to cancel)"
    else
        echo "✅ GNOME hotkeys already present"
    fi
}

# Helper: add keybinding for KDE Plasma
add_kde() {
    # Use kwriteconfig5/6 to add global shortcuts
    KDE_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/kglobalshortcutsrc"
    
    if command -v kwriteconfig6 >/dev/null || command -v kwriteconfig5 >/dev/null; then
        KWRITE=$(command -v kwriteconfig6 || command -v kwriteconfig5)
        
        # Check if already configured
        if ! grep -q 'qiro-gui' "$KDE_CONFIG" 2>/dev/null; then
            # Add custom shortcuts
            $KWRITE --file kglobalshortcutsrc --group "qiro" --key "toggle" "Meta+Alt+W,none,qiro dictation toggle"
            $KWRITE --file kglobalshortcutsrc --group "qiro" --key "cancel" "Meta+Alt+X,none,qiro dictation cancel"
            
            # The actual commands need to be in khotkeys or use a .desktop file approach
            # For KDE, the most reliable is creating a .desktop file and using kglobalaccel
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
            
            # Trigger kbuildsycoca to pick up new .desktop files
            kbuildsycoca6 2>/dev/null || kbuildsycoca5 2>/dev/null || true
            
            echo "✅ KDE .desktop files created — configure Meta+Alt+W/X in System Settings → Shortcuts → Custom Shortcuts"
        else
            echo "✅ KDE shortcuts already present"
        fi
    else
        echo "⚠️  KDE detected but kwriteconfig not found — add shortcuts manually in System Settings"
    fi
}

# Helper: add keybinding for XFCE
add_xfce() {
    if command -v xfconf-query >/dev/null; then
        # XFCE uses xfconf for keyboard shortcuts
        CHANNEL="commands"
        PROP_TOGGLE="/commands/custom/<Super><Alt>w"
        PROP_CANCEL="/commands/custom/<Super><Alt>x"
        
        if ! xfconf-query -c "$CHANNEL" -p "$PROP_TOGGLE" >/dev/null 2>&1; then
            xfconf-query -c "$CHANNEL" -p "$PROP_TOGGLE" --create -t string -s "~/.local/bin/qiro-gui toggle"
            xfconf-query -c "$CHANNEL" -p "$PROP_CANCEL" --create -t string -s "~/.local/bin/qiro-gui cancel"
            echo "✅ XFCE hotkeys added"
        else
            echo "✅ XFCE hotkeys already present"
        fi
    else
        echo "⚠️  XFCE detected but xfconf-query not found"
    fi
}

# Helper: add keybinding for generic Wayland (using a systemd user service + dbus activation)
add_wayland_generic() {
    # Create a systemd user service that can be triggered via busctl
    SERVICE_DIR="$HOME/.config/systemd/user"
    mkdir -p "$SERVICE_DIR"
    
    cat > "$SERVICE_DIR/qiro-gui.service" <<'EOF'
[Unit]
Description=qiro dictation widget
After=graphical-session.target

[Service]
Type=simple
ExecStart=%h/.local/bin/qiro-gui toggle
Environment=DISPLAY=%{DISPLAY}
Environment=WAYLAND_DISPLAY=%{WAYLAND_DISPLAY}
Environment=XDG_RUNTIME_DIR=%{XDG_RUNTIME_DIR}
Restart=no
EOF
    
    systemctl --user daemon-reload
    echo "✅ Created systemd user service: qiro-gui.service"
    echo "   You can bind any key to: systemctl --user start qiro-gui.service"
}

# Apply the appropriate keybinding
case "$WM" in
    hyprland)   add_hyprland ;;
    sway)       add_sway ;;
    i3)         add_i3 ;;
    gnome)      add_gnome ;;
    kde)        add_kde ;;
    xfce)       add_xfce ;;
    mate|cinnamon)
        # MATE and Cinnamon use similar gsettings to GNOME
        add_gnome
        ;;
    *)
        echo "⚠️  Unknown WM/DE — adding generic Wayland systemd service"
        add_wayland_generic
        echo ""
        echo "   To bind a key, use your WM's config or a tool like:"
        echo "   - sway/hyprland/i3: add to config (see examples above)"
        echo "   - GNOME/KDE/XFCE: use Settings → Keyboard Shortcuts"
        echo "   - Generic: bind key to 'systemctl --user start qiro-gui.service'"
        ;;
esac

# ═══════════════════════════════════════════════════════════════════════════
# 7️⃣  Create a .desktop file for app launchers / menu integration
# ═══════════════════════════════════════════════════════════════════════════
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/qiro.desktop" <<'EOF'
[Desktop Entry]
Version=1.0
Type=Application
Name=qiro Dictation
Comment=Push-to-talk dictation (Groq Whisper)
Exec=~/.local/bin/qiro-gui toggle
Icon=audio-input-microphone
Terminal=false
Categories=Utility;AudioVideo;
StartupNotify=false
EOF

# ═══════════════════════════════════════════════════════════════════════════
# 8️⃣  Verify installation
# ═══════════════════════════════════════════════════════════════════════════
echo ""
echo "🔍 Verifying installation..."

# Check binaries
for bin in qiro qiro-gui; do
    if [[ -x "$HOME/.local/bin/$bin" ]]; then
        echo "✅ $HOME/.local/bin/$bin"
    else
        echo "❌ $HOME/.local/bin/$bin NOT FOUND"
    fi
done

# Check config
if [[ -f "$CONF" && -s "$CONF" ]]; then
    echo "✅ Config: $CONF"
else
    echo "⚠️  Config not found or empty: $CONF"
fi

# Check API key
if [[ -n "${GROQ_API_KEY:-}" ]]; then
    echo "✅ Groq API key loaded"
else
    echo "⚠️  Groq API key not set — run: qiro setup"
fi

# Check dependencies
for dep in pw-record curl jq wtype ydotool python3; do
    if command -v "$dep" >/dev/null; then
        echo "✅ $dep"
    else
        echo "❌ $dep MISSING"
    fi
done

# Check GTK4 layer shell
if python3 -c "import gi; gi.require_version('Gtk4LayerShell', '1.0'); from gi.repository import Gtk4LayerShell" 2>/dev/null; then
    echo "✅ GTK4 Layer Shell"
else
    echo "❌ GTK4 Layer Shell MISSING (widget won't work)"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 9️⃣  Final instructions
# ═══════════════════════════════════════════════════════════════════════════
echo ""
echo "═══════════════════════════════════════════════════════════════════════"
echo "🎉 qiro installed successfully!"
echo "═══════════════════════════════════════════════════════════════════════"
echo ""
echo "📋 NEXT STEPS:"
echo ""
echo "1️⃣  If you were added to 'input' group, LOG OUT AND BACK IN (or reboot)"
echo ""
echo "2️⃣  Test the widget:"
echo "    ~/.local/bin/qiro-gui show"
echo "    (You should see a floating mic icon — click it to record)"
echo ""
echo "3️⃣  Use your shortcut key:"
case "$WM" in
    hyprland)   echo "    Super+Alt+W  — toggle widget" ;;
    sway|i3)    echo "    Super+Alt+W  — toggle widget" ;;
    gnome)      echo "    Super+Alt+W  — toggle widget" ;;
    kde)        echo "    Meta+Alt+W   — configure in Settings → Shortcuts → Custom" ;;
    xfce)       echo "    Super+Alt+W  — toggle widget" ;;
    *)          echo "    Bind a key to: systemctl --user start qiro-gui.service" ;;
esac
echo "    Super+Alt+X  — cancel/hide (most DEs)"
echo ""
echo "4️⃣  CLI usage (no widget needed):"
echo "    qiro              # toggle recording"
echo "    qiro start        # begin recording"
echo "    qiro stop         # finish, transcribe, insert text"
echo "    qiro cancel       # discard recording"
echo "    qiro status       # recording | idle"
echo ""
echo "📁 Config file: $CONF"
echo "📝 History:     $REPO_DIR/history/"
echo ""
echo "💡 TIP: The widget floats above all windows. Left-click = record/stop."
echo "        Right-click = cancel. Drag to reposition."
echo ""
