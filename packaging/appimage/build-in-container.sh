#!/bin/bash
# Assemble the qiro AppDir and turn it into a single AppImage file.
# This script runs inside the build image (see Dockerfile).

set -euo pipefail

SRC="${SRC:-/src}"
OUT="${OUT:-$SRC/dist}"
BUILD="$SRC/build"
APPDIR="$BUILD/qiro.AppDir"
TOOLS="$BUILD/tools"
APPIMAGE="$OUT/qiro-x86_64.AppImage"

log() { printf '==> %s\n' "$*"; }

rm -rf "$BUILD"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib" "$APPDIR/usr/share/applications" \
         "$APPDIR/usr/share/icons/hicolor/scalable/apps" "$OUT" "$TOOLS"

# --------------------------------------------------------------- qiro files --
log "copying qiro"
install -m 755 "$SRC/bin/qiro" "$SRC/bin/qiro-gui" "$SRC/bin/qiro-update" "$APPDIR/usr/bin/"
install -m 644 "$SRC/bin/qiro-gui.py" "$SRC/bin/qiro_preview.py" "$APPDIR/usr/bin/"
install -m 644 "$SRC/etc/config.example" "$APPDIR/usr/etc-config.example"
mkdir -p "$APPDIR/usr/assets/widget"
install -m 644 "$SRC"/assets/widget/*.png "$APPDIR/usr/assets/widget/"

# -------------------------------------------------------------------- python --
log "bundling python"
PYVER="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
PYBIN="$(readlink -f "$(command -v python3)")"
install -m 755 "$PYBIN" "$APPDIR/usr/bin/python3"
cp -a "/usr/lib/python$PYVER" "$APPDIR/usr/lib/"
ln -sfn python3 "$APPDIR/usr/bin/python$PYVER"
# Not needed to run qiro; leaving them out keeps the image smaller.
rm -rf "$APPDIR/usr/lib/python$PYVER/test" "$APPDIR/usr/lib/python$PYVER/idlelib" \
       "$APPDIR/usr/lib/python$PYVER/tkinter" "$APPDIR/usr/lib/python$PYVER/turtledemo" \
       "$APPDIR/usr/lib/python$PYVER/ensurepip" "$APPDIR/usr/lib/python$PYVER/lib2to3" \
       "$APPDIR/usr/lib/python$PYVER/distutils"
mkdir -p "$APPDIR/usr/lib/python3/dist-packages"
cp -a /usr/lib/python3/dist-packages/gi "$APPDIR/usr/lib/python3/dist-packages/"

# The live preview talks to Gemini over a WebSocket. Ubuntu 22.04 only ships
# an old version, so bundle the pure-Python websockets package that qiro is
# tested with (the copy in the repo venv, or pip when it is available).
log "bundling websockets"
WS_SRC="$(ls -d "$SRC"/venv/lib/python*/site-packages/websockets 2>/dev/null | head -n 1 || true)"
if [[ -n "$WS_SRC" && -d "$WS_SRC" ]]; then
    cp -a "$WS_SRC" "$APPDIR/usr/lib/python3/dist-packages/"
    find "$APPDIR/usr/lib/python3/dist-packages/websockets" \
        \( -name '*.so' -o -name '__pycache__' \) -prune -exec rm -rf {} +
else
    WS_URL="$(curl -fsSL https://pypi.org/pypi/websockets/17.4/json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(next(u["url"] for u in d["urls"] if u["filename"].endswith("py3-none-any.whl")))')"
    curl -fsSL -o /tmp/websockets.whl "$WS_URL"
    python3 -m zipfile -e /tmp/websockets.whl "$APPDIR/usr/lib/python3/dist-packages/"
    rm -f /tmp/websockets.whl
fi
if [[ ! -d "$APPDIR/usr/lib/python3/dist-packages/websockets" ]]; then
    echo "build-in-container: websockets was not bundled" >&2
    exit 1
fi

# --------------------------------------------------------------------- gtk4 --
log "bundling gtk4 and typelibs"
mkdir -p "$APPDIR/usr/lib/x86_64-linux-gnu/girepository-1.0"
cp -a /usr/lib/x86_64-linux-gnu/girepository-1.0/*.typelib \
      "$APPDIR/usr/lib/x86_64-linux-gnu/girepository-1.0/"

log "bundling glib schemas"
mkdir -p "$APPDIR/usr/share/glib-2.0/schemas"
cp /usr/share/glib-2.0/schemas/gschemas.compiled "$APPDIR/usr/share/glib-2.0/schemas/"

log "bundling icons"
cp -a /usr/share/icons/Adwaita "$APPDIR/usr/share/icons/"
install -m 644 "$SRC/packaging/appimage/qiro.svg" \
        "$APPDIR/usr/share/icons/hicolor/scalable/apps/qiro.svg"

log "bundling gdk-pixbuf loaders"
mkdir -p "$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders"
cp /usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/2.10.0/loaders/*.so \
   "$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders/" 2>/dev/null || true
# The loaders live at a path that only exists at run time. Write a placeholder
# into the cache; AppRun fills in the real path when the image starts.
PIXBUF_QUERY="$(command -v gdk-pixbuf-query-loaders || true)"
[[ -n "$PIXBUF_QUERY" ]] || PIXBUF_QUERY="/usr/lib/x86_64-linux-gnu/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders"
"$PIXBUF_QUERY" \
    "$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders/"*.so \
    > "$APPDIR/usr/lib/gdk-pixbuf-2.0/loaders.cache"
sed -i "s|$APPDIR/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders|@APPDIR@/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders|g" \
    "$APPDIR/usr/lib/gdk-pixbuf-2.0/loaders.cache"

# ------------------------------------------------------- shared libraries ----
# Copy every shared library that the bundled programs and plugins need.
# libc, the loader, the graphics driver and the sound stack stay on the host:
# the distribution must supply those.
log "copying shared libraries"
EXCLUDE='^(ld-linux.*|libc\.so.*|libm\.so.*|libdl\.so.*|libpthread\.so.*|librt\.so.*|libresolv\.so.*|libnss_.*|libanl\.so.*|libutil\.so.*|libmvec\.so.*|libGL\.so.*|libGLX\.so.*|libEGL\.so.*|libGLESv2\.so.*|libGLdispatch\.so.*|libdrm\.so.*|libgbm\.so.*|libvulkan\.so.*|libwayland-egl\.so.*|libasound\.so.*)$'

declare -A SEEN=()
queue=()
for seed in \
    "$APPDIR/usr/bin/python3" \
    "/usr/lib/x86_64-linux-gnu/libgtk-4.so.1" \
    "/usr/lib/x86_64-linux-gnu/libgtk4-layer-shell.so.0" \
    "/usr/lib/x86_64-linux-gnu/libgirepository-1.0.so.1" \
    "/usr/lib/x86_64-linux-gnu/libgdk_pixbuf-2.0.so.0" \
    "$APPDIR"/usr/lib/python3/dist-packages/gi/*.so \
    "$APPDIR"/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders/*.so; do
    [[ -e "$seed" ]] || continue
    if [[ "$seed" != "$APPDIR"/* ]]; then
        base="$(basename "$seed")"
        SEEN[$base]=1
        cp -L "$seed" "$APPDIR/usr/lib/$base"
        seed="$APPDIR/usr/lib/$base"
    fi
    queue+=("$seed")
done

while (( ${#queue[@]} )); do
    obj="${queue[0]}"
    queue=("${queue[@]:1}")
    while read -r lib; do
        [[ -z "$lib" || ! -e "$lib" ]] && continue
        base="$(basename "$lib")"
        [[ "$base" =~ $EXCLUDE ]] && continue
        [[ -n "${SEEN[$base]:-}" ]] && continue
        SEEN[$base]=1
        if [[ ! -e "$APPDIR/usr/lib/$base" ]]; then
            cp -L "$lib" "$APPDIR/usr/lib/$base"
        fi
        queue+=("$APPDIR/usr/lib/$base")
    done < <(ldd "$obj" 2>/dev/null | awk '/=> \// {print $3}')
done

# ------------------------------------------------------------------- metadata -
log "writing desktop entry and launcher"
install -m 755 "$SRC/packaging/appimage/AppRun" "$APPDIR/AppRun"
install -m 644 "$SRC/packaging/appimage/qiro.svg" "$APPDIR/qiro.svg"
desktop-file-install --dir="$APPDIR/usr/share/applications" \
    --set-icon=qiro "$SRC/packaging/appimage/qiro.desktop"
# appimagetool wants the desktop entry and icon at the top level too.
install -m 644 "$SRC/packaging/appimage/qiro.desktop" "$APPDIR/qiro.desktop"

# --------------------------------------------------------------- appimagetool --
TOOL="$TOOLS/appimagetool"
if [[ ! -x "$TOOL" ]]; then
    log "downloading appimagetool"
    (curl -fLsS --retry 3 -o "$TOOL" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage || \
     curl -fLsS --retry 3 -o "$TOOL" \
        https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage)
    chmod +x "$TOOL"
fi

log "building $APPIMAGE"
ARCH=x86_64 "$TOOL" --appimage-extract-and-run \
    --comp zstd --mksquashfs-opt -Xcompression-level --mksquashfs-opt 19 \
    "$APPDIR" "$APPIMAGE"

chmod +x "$APPIMAGE"
ls -lh "$APPIMAGE"
log "done"
