# Build image for the qiro AppImage.
#
# Ubuntu 24.04 is the build host: it has GTK 4.14 (qiro's widget uses
# Gtk.CssProvider.load_from_string, which needs GTK 4.12 or newer), and its
# glibc is old enough for the AppImage to also start on newer distributions.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git file \
        build-essential meson ninja-build pkg-config \
        python3 python3-gi gir1.2-gtk-4.0 \
        libgtk-4-1 libgtk-4-common libgtk-4-dev \
        libglib2.0-dev libgirepository1.0-dev gobject-introspection \
        libwayland-dev wayland-protocols libxkbcommon-dev \
        libgdk-pixbuf-2.0-0 libgdk-pixbuf2.0-bin \
        adwaita-icon-theme librsvg2-common \
        squashfs-tools zsync desktop-file-utils \
    && rm -rf /var/lib/apt/lists/*

# gtk4-layer-shell lets the floating icon sit on top of windows without
# stealing focus. Ubuntu 24.04 has no package for it, so build it here.
RUN set -eux; \
    git clone --quiet --depth 1 --branch v1.0.4 \
        https://github.com/wmww/gtk4-layer-shell.git /tmp/ls; \
    meson setup /tmp/ls/build /tmp/ls --prefix=/usr \
        -Dexamples=false -Ddocs=false -Dtests=false -Dvapi=false >/dev/null; \
    ninja -C /tmp/ls/build >/dev/null; \
    ninja -C /tmp/ls/build install >/dev/null; \
    rm -rf /tmp/ls

WORKDIR /src
