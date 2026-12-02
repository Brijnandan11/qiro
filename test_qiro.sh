#!/usr/bin/env bash
# Test script to verify qiro installation and widget functionality

set -euo pipefail

echo "🧪 Testing qiro installation..."
echo ""

# Test 1: Check binaries
echo "1️⃣  Checking binaries..."
for bin in qiro qiro-gui; do
    if command -v "$bin" >/dev/null; then
        echo "   ✅ $bin found at $(command -v "$bin")"
    else
        echo "   ❌ $bin NOT FOUND in PATH"
        if [[ -x "$HOME/.local/bin/$bin" ]]; then
            echo "      (but exists at ~/.local/bin/$bin — add to PATH)"
        fi
    fi
done

# Test 2: Check config
echo ""
echo "2️⃣  Checking config..."
CONF="$HOME/.config/qiro/config"
if [[ -f "$CONF" ]]; then
    echo "   ✅ Config exists: $CONF"
    if grep -q "GROQ_API_KEY=" "$CONF"; then
        KEY=$(sed -n 's/^GROQ_API_KEY=//p' "$CONF" | tail -n 1 | tr -d '"' | tr -d "'")
        if [[ "$KEY" == gsk_* || "$KEY" == sk-* ]]; then
            echo "   ✅ Groq API key configured"
        else
            echo "   ⚠️  API key empty — run: qiro setup"
        fi
    else
        echo "   ⚠️  No API key in config — run: qiro setup"
    fi
else
    echo "   ❌ Config not found — run: qiro setup"
fi

# Test 3: Check dependencies
echo ""
echo "3️⃣  Checking dependencies..."
for dep in pw-record curl jq python3; do
    if command -v "$dep" >/dev/null; then
        echo "   ✅ $dep"
    else
        echo "   ❌ $dep MISSING"
    fi
done

# Check typing tools
echo ""
echo "   Typing tools (need at least one):"
for dep in ydotool wtype; do
    if command -v "$dep" >/dev/null; then
        echo "   ✅ $dep"
    else
        echo "   ⚠️  $dep not found"
    fi
done

# Check ydotool socket
if [[ -S "${YDOTOOL_SOCKET:-${XDG_RUNTIME_DIR:-/tmp}/.ydotool_socket}" ]]; then
    echo "   ✅ ydotool socket active"
elif command -v ydotool >/dev/null; then
    echo "   ⚠️  ydotool installed but socket not found — start ydotoold"
fi

# Test 4: Check GTK4 Layer Shell
echo ""
echo "4️⃣  Checking GTK4 Layer Shell..."
if python3 -c "import gi; gi.require_version('Gtk4LayerShell', '1.0'); from gi.repository import Gtk4LayerShell" 2>/dev/null; then
    echo "   ✅ GTK4 Layer Shell available"
else
    echo "   ❌ GTK4 Layer Shell NOT FOUND — widget won't work"
    echo "      Install: libgtk4-layer-shell0 (Debian/Ubuntu) or gtk4-layer-shell (Arch/Fedora)"
fi

# Test 5: Check compositor
echo ""
echo "5️⃣  Detecting compositor..."
if [[ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]]; then
    echo "   ✅ Hyprland detected"
elif [[ -n "${SWAYSOCK:-}" ]]; then
    echo "   ✅ Sway detected"
elif [[ -n "${WAYLAND_DISPLAY:-}" ]]; then
    echo "   ✅ Wayland session (${XDG_CURRENT_DESKTOP:-unknown})"
else
    echo "   ⚠️  Not on Wayland (X11 or TTY) — widget requires Wayland"
fi

# Test 6: Quick widget test
echo ""
echo "6️⃣  Testing widget startup (3 second test)..."
timeout 3s qiro-gui show 2>&1 | head -20 || true
echo "   (If widget appeared and disappeared, it's working!)"

# Test 7: CLI test
echo ""
echo "7️⃣  Testing CLI..."
if qiro status 2>/dev/null; then
    echo "   ✅ qiro CLI works"
else
    echo "   ❌ qiro CLI failed"
fi

echo ""
echo "═══════════════════════════════════════════════════════════"
echo "📋 SUMMARY"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "If all checks pass, press your shortcut key (Super+Alt+W) to test."
echo ""
echo "Common fixes:"
echo "  • Widget doesn't appear: Log out/in (for input group), ensure Wayland"
echo "  • Typing doesn't work: Start ydotoold (systemctl --user start ydotool)"
echo "  • No API key: Run 'qiro setup' and enter your Groq key"
echo "  • Shortcut not working: Check your DE/WM settings, or run install again"
echo ""
