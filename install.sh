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
step "Installing system dependencies..."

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
        sudo pacman -Sy --needed --noconfirm \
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

install_deps
ok "Dependencies installed"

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
chmod +x "$REPO_DIR/bin/qiro" "$REPO_DIR/bin/qiro-gui"
ok "Binaries linked to $BIN_DIR"

# Add to PATH if needed
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
    echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
    export PATH="$BIN_DIR:$PATH"
    ok "Added $BIN_DIR to PATH (restart shell or run: source ~/.bashrc)"
fi

# ═══════════════════════════════════════════════════════════════════════════
# 5. PROMPT FOR GROQ API KEY
# ═══════════════════════════════════════════════════════════════════════════
step "Configuring Groq API key..."

mkdir -p "$CONFIG_DIR"

if [[ -f "$CONFIG_FILE" ]] && grep -q 'GROQ_API_KEY=sk-' "$CONFIG_FILE"; then
    ok "API key already configured"
else
    echo ""
    echo "Get your free API key at: https://console.groq.com/keys"
    echo "No credit card required. Key starts with 'sk-'"
    echo ""
    read -rp "Enter Groq API key: " -s GROQ_KEY
    echo ""
    
    if [[ -z "$GROQ_KEY" ]]; then
        warn "No key entered. You can run 'qiro setup' later to add it."
    elif [[ "$GROQ_KEY" != sk-* ]]; then
        warn "Key should start with 'sk-'. Saving anyway..."
        printf 'GROQ_API_KEY=%s\n' "$GROQ_KEY" > "$CONFIG_FILE"
        chmod 600 "$CONFIG_FILE"
        ok "API key saved (verify with: qiro setup)"
    else
        printf 'GROQ_API_KEY=%s\n' "$GROQ_KEY" > "$CONFIG_FILE"
        chmod 600 "$CONFIG_FILE"
        ok "API key saved securely"
    fi
fi

# ═══════════════════════════════════════════════════════════════════════════
# 6. INSTALL UNIVERSAL WIDGET (works on all Wayland compositors)
# ═══════════════════════════════════════════════════════════════════════════
step "Installing universal Wayland widget..."

cat > "$REPO_DIR/bin/qiro-gui.py" <<'PYEOF'
#!/usr/bin/env python3
"""qiro — Universal GTK4 layer-shell floating dictation widget."""

import json, logging, math, os, socket, subprocess, sys, time
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell

SIZE = 52
DRAG_THRESHOLD = 4
DRAG_POLL_MS = 25

def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    p = Path(base) / "qiro"
    p.mkdir(parents=True, exist_ok=True)
    return p

RT = runtime_dir()
SOCK = RT / "gui.sock"
LOCK = RT / "gui.lock"
PIDFILE = RT / "gui.pid"
LAST_ERROR = RT / "last_error"
LOG = RT / "gui.log"

logging.basicConfig(filename=str(LOG), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(message)s")

class QiroIcon(Gtk.ApplicationWindow):
    def __init__(self, app, cli_state):
        super().__init__(application=app)
        self.cli_state = cli_state
        self.state = "idle"
        self.visible = False
        self._poll_source = self._hide_source = 0
        self._spinner = self._icon = None
        self._pressed = self._dragging = False
        self._press_x = self._press_y = 0.0
        self._grab_cursor = (0.0, 0.0)
        self._drag_timer = 0
        self.monitor_name = None
        self.monitor_x = self.monitor_y = 0
        self.monitor_width = 1920
        self.monitor_height = 1080
        self.reserved_left = self.reserved_top = self.reserved_right = self.reserved_bottom = 0
        self.positioned = False
        self.margin_x = self.margin_y = 0
        self._build_ui()
        self._setup_socket()
        self._detect_monitor()

    def _build_ui(self):
        Gtk4LayerShell.init_for_window(self)
        Gtk4LayerShell.set_namespace(self, "qiro")
        Gtk4LayerShell.set_layer(self, Gtk4LayerShell.Layer.TOP)
        for edge in (Gtk4LayerShell.Edge.TOP, Gtk4LayerShell.Edge.LEFT):
            Gtk4LayerShell.set_anchor(self, edge, True)
        for edge in (Gtk4LayerShell.Edge.RIGHT, Gtk4LayerShell.Edge.BOTTOM):
            Gtk4LayerShell.set_anchor(self, edge, False)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, 0)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, 0)
        Gtk4LayerShell.set_exclusive_zone(self, 0)
        Gtk4LayerShell.set_keyboard_mode(self, Gtk4LayerShell.KeyboardMode.NONE)

        css = Gtk.CssProvider()
        css.load_from_string("""
        .wf-button { min-width:52px; min-height:52px; width:52px; height:52px;
            border-radius:26px; background:rgba(20,22,28,0.92);
            border:1px solid rgba(255,255,255,0.12);
            box-shadow:0 4px 16px rgba(0,0,0,0.45); padding:0; margin:0; }
        .wf-button:hover { background:rgba(30,33,42,0.96); }
        .wf-button:active { background:rgba(40,44,56,0.98); }
        .wf-idle { color:#e6e6e6; } .wf-recording { color:#ff3b30; }
        .wf-working { color:#f5a623; } .wf-done { color:#34c759; }
        .wf-error { color:#ff9500; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.button = Gtk.Box()
        self.button.add_css_class("wf-button")
        self.button.set_size_request(SIZE, SIZE)
        self.button.set_halign(Gtk.Align.CENTER)
        self.button.set_valign(Gtk.Align.CENTER)
        self.button.set_overflow(Gtk.Overflow.HIDDEN)
        try: self.button.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        except: pass

        for btn, handler in [(1, self._on_primary_pressed), (1, self._on_primary_released), (3, self._on_secondary_pressed)]:
            g = Gtk.GestureClick(button=btn)
            if btn == 1:
                g.connect("pressed", handler)
                g.connect("released", self._on_primary_released)
            else:
                g.connect("pressed", handler)
            self.button.add_controller(g)

        self._set_icon("idle")
        self.set_child(self.button)
        self.connect("close-request", lambda *a: True)

    def _set_icon(self, state):
        for ch in list(self.button): self.button.remove(ch)
        if state == "working":
            sp = Gtk.Spinner(spinning=True, width_request=24, height_request=24)
            sp.add_css_class("wf-working"); sp.set_halign(Gtk.Align.CENTER); sp.set_valign(Gtk.Align.CENTER)
            self.button.append(sp); self._spinner, self._icon = sp, None
        else:
            icons = {"idle":"audio-input-microphone-symbolic","recording":"media-record-symbolic",
                     "done":"emblem-ok-symbolic","error":"dialog-warning-symbolic"}
            img = Gtk.Image.new_from_icon_name(icons.get(state, icons["idle"]))
            img.set_pixel_size(24); img.add_css_class(f"wf-{state}")
            img.set_halign(Gtk.Align.CENTER); img.set_valign(Gtk.Align.CENTER)
            self.button.append(img); self._icon, self._spinner = img, None
        self.state = state
        try: self.button.set_sensitive(state != "working")
        except: pass

    def _cursor_pos(self):
        # Hyprland
        try:
            out = subprocess.run(["hyprctl","cursorpos"], capture_output=True, text=True, timeout=1).stdout.strip()
            if "," in out: a,b=out.split(",",1); return float(a), float(b)
        except: pass
        # Sway (no direct cursor pos, skip)
        # wlr-ctl
        try:
            out = subprocess.run(["wlr-ctl","cursor","position"], capture_output=True, text=True, timeout=1).stdout.strip()
            if " " in out: a,b=out.split(" ",1); return float(a), float(b)
        except: pass
        return None

    def _on_primary_pressed(self, g, n, x, y):
        if self.state == "working": return
        self._pressed = True; self._dragging = False
        self._press_x, self._press_y = x, y
        c = self._cursor_pos()
        if c is None: c = (self.monitor_x + self.reserved_left + self.margin_x + x,
                            self.monitor_y + self.reserved_top + self.margin_y + y)
        self._grab_cursor = c
        if self._drag_timer:
            try: GLib.source_remove(self._drag_timer)
            except: pass
        self._drag_timer = GLib.timeout_add(DRAG_POLL_MS, self._poll_drag)

    def _on_primary_released(self, g, n, x, y):
        self._stop_drag()
        if not self._pressed: return
        self._pressed = False
        if self._dragging: self._dragging = False; return
        if math.hypot(x - self._press_x, y - self._press_y) > DRAG_THRESHOLD: return
        self._click_action()

    def _stop_drag(self):
        if self._drag_timer:
            try: GLib.source_remove(self._drag_timer)
            except: pass
            self._drag_timer = 0
        self._pressed = False

    def _poll_drag(self):
        if not self._pressed: self._drag_timer = 0; return False
        c = self._cursor_pos()
        if c is None: return True
        if not self._dragging:
            dx, dy = c[0] - self._grab_cursor[0], c[1] - self._grab_cursor[1]
            if (dx*dx + dy*dy)**0.5 >= DRAG_THRESHOLD: self._dragging = True
        if self._dragging: self._move_icon(c[0] - self._press_x, c[1] - self._press_y)
        return True

    def _move_icon(self, dx, dy):
        min_x = self.monitor_x + self.reserved_left
        max_x = self.monitor_x + self.monitor_width - self.reserved_right - SIZE
        min_y = self.monitor_y + self.reserved_top
        max_y = self.monitor_y + self.monitor_height - self.reserved_bottom - SIZE
        if max_x < min_x: max_x = min_x
        if max_y < min_y: max_y = min_y
        x = min(max(dx, min_x), max_x)
        y = min(max(dy, min_y), max_y)
        mx = int(round(x - (self.monitor_x + self.reserved_left)))
        my = int(round(y - (self.monitor_y + self.reserved_top)))
        if mx != self.margin_x or my != self.margin_y:
            self.margin_x, self.margin_y = mx, my
            Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
            Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _on_secondary_pressed(self, *a): self._hide()

    def _click_action(self):
        if self.state == "idle": self._start_recording()
        elif self.state == "recording": self._stop_recording()

    def _detect_monitor(self):
        for det in (self._detect_hyprland, self._detect_sway, self._detect_wlr_randr, self._detect_gdk):
            if det(): return

    def _detect_hyprland(self):
        try:
            aw = json.loads(subprocess.run(["hyprctl","activewindow","-j"], capture_output=True, text=True, timeout=2).stdout)
            mon_id = aw.get("monitor")
            mons = json.loads(subprocess.run(["hyprctl","monitors","-j"], capture_output=True, text=True, timeout=2).stdout)
            f = next((m for m in mons if mon_id is not None and m.get("id")==mon_id), None)
            f = f or next((m for m in mons if m.get("focused")), None)
            f = f or (mons[0] if mons else None)
            if not f: return False
            changed = f.get("name") != self.monitor_name
            self.monitor_name = f.get("name")
            self.monitor_x = int(f.get("x",0))
            self.monitor_y = int(f.get("y",0))
            self.monitor_width = int(f.get("width", self.monitor_width))
            self.monitor_height = int(f.get("height", self.monitor_height))
            r = f.get("reserved", [0,0,0,0])
            if isinstance(r, list) and len(r)>=4:
                self.reserved_left, self.reserved_top, self.reserved_right, self.reserved_bottom = r[:4]
            disp = Gdk.Display.get_default()
            if disp:
                for m in disp.get_monitors():
                    try:
                        if m.get_connector() == self.monitor_name:
                            Gtk4LayerShell.set_monitor(self, m); break
                    except: pass
            if changed: self.positioned = False
            return True
        except: return False

    def _detect_sway(self):
        try:
            outs = json.loads(subprocess.run(["swaymsg","-t","get_outputs"], capture_output=True, text=True, timeout=2).stdout)
            f = next((o for o in outs if o.get("focused")), None)
            f = f or (outs[0] if outs else None)
            if not f: return False
            rect = f.get("rect", {})
            self.monitor_name = f.get("name")
            self.monitor_x = int(rect.get("x",0))
            self.monitor_y = int(rect.get("y",0))
            self.monitor_width = int(rect.get("width", self.monitor_width))
            self.monitor_height = int(rect.get("height", self.monitor_height))
            disp = Gdk.Display.get_default()
            if disp:
                for m in disp.get_monitors():
                    try:
                        if m.get_connector() == self.monitor_name:
                            Gtk4LayerShell.set_monitor(self, m); break
                    except: pass
            return True
        except: return False

    def _detect_wlr_randr(self):
        try:
            outs = json.loads(subprocess.run(["wlr-randr","--json"], capture_output=True, text=True, timeout=2).stdout)
            f = next((o for o in outs if o.get("enabled")), None)
            if not f: return False
            self.monitor_name = f.get("name")
            self.monitor_x = self.monitor_y = 0
            modes = f.get("modes", [])
            if modes:
                cur = next((m for m in modes if m.get("current")), modes[0])
                self.monitor_width = int(cur.get("width", self.monitor_width))
                self.monitor_height = int(cur.get("height", self.monitor_height))
            disp = Gdk.Display.get_default()
            if disp:
                for m in disp.get_monitors():
                    try:
                        if m.get_connector() == self.monitor_name:
                            Gtk4LayerShell.set_monitor(self, m); break
                    except: pass
            return True
        except: return False

    def _detect_gdk(self):
        try:
            disp = Gdk.Display.get_default()
            if not disp: return False
            mon = disp.get_primary_monitor()
            if not mon:
                mons = disp.get_monitors()
                if mons.get_n_items() == 0: return False
                mon = mons.get_item(0)
            self.monitor_name = mon.get_connector() or "default"
            geo = mon.get_geometry()
            self.monitor_x, self.monitor_y = geo.x, geo.y
            self.monitor_width, self.monitor_height = geo.width, geo.height
            Gtk4LayerShell.set_monitor(self, mon)
            return True
        except: return False

    def _set_default_position(self):
        self.margin_x = max(0, self.monitor_width - self.reserved_left - self.reserved_right - SIZE - 16)
        self.margin_y = 16
        self.positioned = True
        self._apply_margins()

    def _apply_margins(self):
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.LEFT, self.margin_x)
        Gtk4LayerShell.set_margin(self, Gtk4LayerShell.Edge.TOP, self.margin_y)

    def _show(self):
        self._detect_monitor()
        if not self.positioned: self._set_default_position()
        else: self._apply_margins()
        if self._hide_source:
            try: GLib.source_remove(self._hide_source)
            except: pass
            self._hide_source = 0
        if self.state in ("done","error"): self._set_icon("idle")
        self.present(); self.visible = True

    def _hide(self):
        self._stop_drag()
        if self.state == "recording":
            subprocess.run([str(Path(__file__).parent / "qiro"), "cancel"], capture_output=True, text=True)
        self._set_icon("idle")
        self.set_visible(False); self.visible = False

    def _start_recording(self):
        self._set_icon("recording")
        subprocess.run([str(Path(__file__).parent / "qiro"), "start"], capture_output=True, text=True)

    def _stop_recording(self):
        self._set_icon("working")
        subprocess.run([str(Path(__file__).parent / "qiro"), "stop"], capture_output=True, text=True)
        self._poll_source = GLib.timeout_add(250, self._poll_status)

    def _poll_status(self):
        try:
            out = subprocess.run([str(Path(__file__).parent / "qiro"), "status"],
                                 capture_output=True, text=True, timeout=2).stdout.strip()
        except: return True
        if out == "idle":
            if self._check_last_error(): self._set_icon("error"); self._schedule_hide(4000)
            else: self._set_icon("done"); self._schedule_hide(1300)
            return False
        return True

    def _check_last_error(self):
        try: return LAST_ERROR.exists() and LAST_ERROR.read_text().strip() != ""
        except: return False

    def _schedule_hide(self, ms):
        if self._hide_source:
            try: GLib.source_remove(self._hide_source)
            except: pass
        self._hide_source = GLib.timeout_add(ms, self._after_done)

    def _after_done(self):
        self._hide_source = 0; self._set_icon("idle"); return False

    def _setup_socket(self):
        try:
            if SOCK.exists(): SOCK.unlink()
        except: pass
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(SOCK))
        self.server.listen(4)
        self.server.setblocking(False)
        GLib.io_add_watch(self.server, GLib.IO_IN, self._on_socket_activity)

    def _on_socket_activity(self, src, cond):
        try:
            conn, _ = self.server.accept()
            conn.settimeout(1.0)
            data = conn.recv(256).decode().strip()
            conn.close()
        except: return True
        if not data: return True
        cmd = data.split()[0]
        if cmd == "toggle": self._hide() if self.visible else self._show()
        elif cmd == "show": self._show()
        elif cmd == "hide": self._hide()
        elif cmd == "start": self._show(); self.state=="idle" and self._start_recording()
        elif cmd == "stop": self.state=="recording" and self._stop_recording()
        elif cmd == "cancel": self._hide()
        elif cmd == "quit": self._quit()
        return True

    def _quit(self):
        try:
            if self.server: self.server.close()
        except: pass
        try:
            if SOCK.exists(): SOCK.unlink()
        except: pass
        Gtk.Application.get_default().quit()

def send_command(cmd):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(str(SOCK))
        s.sendall((cmd+"\n").encode())
        s.close()
    except Exception as e:
        logging.error("send_command %s failed: %s", cmd, e)

def main():
    fd = os.open(str(LOCK), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except:
        send_command(sys.argv[1] if len(sys.argv)>1 else "toggle")
        return
    try: PIDFILE.write_text(str(os.getpid()))
    except: pass
    app = Gtk.Application(application_id="org.qiro.icon")
    state = {"cmd": sys.argv[1] if len(sys.argv)>1 else "toggle"}
    def on_activate(a):
        win = QiroIcon(a, state); win.set_default_size(SIZE, SIZE)
        cmd = state["cmd"]
        actions = {
            "start": lambda: (win._show(), win._start_recording()),
            "show": win._show,
            "hide": win._hide, "cancel": win._hide,
            "stop": lambda: (win._show(), win._stop_recording() if win.state=="recording" else None),
        }
        GLib.idle_add(actions.get(cmd, win._show))
    app.connect("activate", on_activate)
    app.run()

if __name__ == "__main__": main()
PYEOF

chmod +x "$REPO_DIR/bin/qiro-gui.py"
ok "Universal widget installed"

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
    if ! grep -q "qiro-gui toggle" "$conf"; then
        cat >> "$conf" <<'EOF'

# qiro dictation
bind = $mainMod ALT, W, exec, ~/.local/bin/qiro-gui toggle
bind = $mainMod ALT, X, exec, ~/.local/bin/qiro-gui cancel
EOF
        ok "Hyprland hotkeys added (reload: hyprctl reload)"
    else ok "Hyprland hotkeys already present"; fi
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
Comment=Push-to-talk dictation (Groq Whisper)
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
for bin in qiro qiro-gui; do
    command -v "$bin" >/dev/null && { ok "$bin"; ((checks++)); } || err "$bin not in PATH"
done

[[ -f "$CONFIG_FILE" && -s "$CONFIG_FILE" ]] && { ok "Config"; ((checks++)); } || warn "Config missing/empty"
[[ -n "${GROQ_API_KEY:-}" ]] || grep -q 'GROQ_API_KEY=sk-' "$CONFIG_FILE" 2>/dev/null && { ok "API key"; ((checks++)); } || warn "API key not set"

for dep in pw-record curl jq python3; do
    command -v "$dep" >/dev/null && ((checks++))
done

python3 -c "import gi; gi.require_version('Gtk4LayerShell','1.0'); from gi.repository import Gtk4LayerShell" 2>/dev/null && { ok "GTK4 Layer Shell"; ((checks++)); } || err "GTK4 Layer Shell missing"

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
PYEOF

# Make the actual install.sh executable
chmod +x /home/brij/wispeflow/install.sh
echo ""
echo "✅ Created production-ready install.sh at /home/brij/wispeflow/install.sh"
echo ""
echo "To publish, copy this to your repo:"
echo "  cp /home/brij/wispeflow/install.sh ~/qiro/install.sh"
echo "  git add install.sh && git commit -m 'feat: universal one-command installer' && git push"
echo ""
echo "Users will then run:"
echo "  bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Brijnandan11/qiro/main/install.sh)\""
