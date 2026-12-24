#!/usr/bin/env bash
# Stahovač – sestavení balíčků .deb, .rpm a Arch/Manjaro .pkg.tar.zst (Python skripty + systémové PyQt6)
# Fedora:  sudo dnf install rpm-build dpkg      (pro oba balíčky)
# Debian/Ubuntu:  sudo apt install dpkg-dev rpm
# Arch/Manjaro:   sudo pacman -S base-devel   (makepkg; spouštět jako běžný uživatel, ne root)
set -e
cd "$(dirname "$(readlink -f "$0")")"

NAME="stahovac"
VERSION="$(grep -m1 '^APP_VERSION' stahovac.py | cut -d'"' -f2)"
RELEASE="1"
DIST="$PWD/dist"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST"

echo "== Stahovač $VERSION =="

# --- společný strom souborů ---------------------------------------------------
ROOT="$WORK/root"
install -Dm755 stahovac.py "$ROOT/opt/$NAME/stahovac.py"
for f in *.py; do
    [ "$f" = "stahovac.py" ] || install -Dm644 "$f" "$ROOT/opt/$NAME/$f"
done
install -Dm644 weby.json             "$ROOT/opt/$NAME/weby.json"
install -Dm644 packaging/icon.png    "$ROOT/usr/share/icons/hicolor/256x256/apps/$NAME.png"
install -Dm644 packaging/icon.png    "$ROOT/usr/share/pixmaps/$NAME.png"

install -d "$ROOT/usr/bin"
cat > "$ROOT/usr/bin/$NAME" <<EOF
#!/bin/sh
exec python3 /opt/$NAME/stahovac.py "\$@"
EOF
chmod 755 "$ROOT/usr/bin/$NAME"

install -d "$ROOT/usr/share/applications"
cat > "$ROOT/usr/share/applications/$NAME.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Stahovač
GenericName=Univerzální stahovač
Comment=Videa, soubory, hostingy, torrenty a cloudová úložiště
Exec=$NAME %U
Icon=$NAME
Terminal=false
Categories=AudioVideo;Video;Network;
Keywords=yt-dlp;iprima;ivysilani;stvr;youtube;video;download;jdownloader;torrent;webshare;
MimeType=x-scheme-handler/magnet;application/x-bittorrent;
StartupWMClass=stahovac
EOF

BUILT=0

# --- DEB ----------------------------------------------------------------------
if command -v dpkg-deb >/dev/null 2>&1; then
    D="$WORK/deb"
    cp -a "$ROOT" "$D"
    mkdir -p "$D/DEBIAN"
    SIZE=$(du -sk "$D" | cut -f1)
    cat > "$D/DEBIAN/control" <<EOF
Package: $NAME
Version: $VERSION-$RELEASE
Section: video
Priority: optional
Architecture: all
Depends: python3, python3-pyqt6, ffmpeg
Recommends: python3-pyqt6.qtsvg, yt-dlp, python3-libtorrent, aria2, rclone, p7zip-full, megatools, wl-clipboard
Replaces: tv-downloader
Conflicts: tv-downloader
Provides: tv-downloader
Installed-Size: $SIZE
Maintainer: Marek Chromý <marekchromy@seznam.cz>
Homepage: https://github.com/krovak1/stahovac
Description: Univerzální stahovač – videa, soubory, hostingy, torrenty, cloud
 Videa z iPrima, ČT, STVR a 1800+ webů (yt-dlp), přímé soubory (aria2c),
 hostingy (Webshare, Google Drive, Dropbox, OneDrive, pCloud, MediaFire, Mega),
 torrenty a cloudová úložiště s přihlášením (rclone). Souběžná fronta,
 navazování, rozbalování archivů, odkazy ze stránky, sledování schránky.
EOF
    cat > "$D/DEBIAN/postinst" <<'EOF'
#!/bin/sh
command -v update-desktop-database >/dev/null && update-desktop-database -q || true
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
exit 0
EOF
    chmod 755 "$D/DEBIAN/postinst"
    dpkg-deb --build --root-owner-group "$D" "$DIST/${NAME}_${VERSION}-${RELEASE}_all.deb" >/dev/null
    echo "✔ DEB: dist/${NAME}_${VERSION}-${RELEASE}_all.deb"
    BUILT=1
else
    echo "– DEB přeskočen (chybí dpkg-deb: sudo dnf install dpkg / sudo apt install dpkg-dev)"
fi

# --- RPM ----------------------------------------------------------------------
if command -v rpmbuild >/dev/null 2>&1; then
    R="$WORK/rpm"
    mkdir -p "$R"/{BUILD,RPMS,SOURCES,SPECS,SRPMS,BUILDROOT}
    tar -C "$ROOT" -czf "$R/SOURCES/$NAME-root.tar.gz" .
    cat > "$R/SPECS/$NAME.spec" <<EOF
Name:           $NAME
Version:        $VERSION
Release:        $RELEASE
Summary:        Univerzální stahovač – videa, soubory, hostingy, torrenty, cloud
License:        MIT
URL:            https://github.com/krovak1/stahovac
Source0:        $NAME-root.tar.gz
BuildArch:      noarch
Obsoletes:      tv-downloader < 3.0
Provides:       tv-downloader = %{version}-%{release}
Requires:       python3
Requires:       python3-pyqt6
Requires:       yt-dlp
Requires:       (ffmpeg or ffmpeg-free)
Recommends:     rb_libtorrent-python3
Recommends:     aria2
Recommends:     rclone
Recommends:     (7zip or p7zip-plugins)
Recommends:     megatools
Recommends:     wl-clipboard
%global debug_package %{nil}
%global __brp_mangle_shebangs %{nil}

%description
Videa z iPrima, ČT, STVR a 1800+ webů (yt-dlp), přímé soubory (aria2c),
hostingy (Webshare, Google Drive, Dropbox, OneDrive, pCloud, MediaFire, Mega),
torrenty a cloudová úložiště s přihlášením (rclone).

%prep
%build
%install
mkdir -p %{buildroot}
tar -C %{buildroot} -xzf %{SOURCE0}

%post
update-desktop-database -q &>/dev/null || :
gtk-update-icon-cache -q /usr/share/icons/hicolor &>/dev/null || :

%files
/opt/$NAME
/usr/bin/$NAME
/usr/share/applications/$NAME.desktop
/usr/share/icons/hicolor/256x256/apps/$NAME.png
/usr/share/pixmaps/$NAME.png
EOF
    rpmbuild --quiet --define "_topdir $R" -bb "$R/SPECS/$NAME.spec"
    cp "$R"/RPMS/noarch/*.rpm "$DIST/"
    echo "✔ RPM: dist/$(basename "$R"/RPMS/noarch/*.rpm)"
    BUILT=1
else
    echo "– RPM přeskočen (chybí rpmbuild: sudo dnf install rpm-build / sudo apt install rpm)"
fi

# --- ARCH / MANJARO -----------------------------------------------------------
if command -v makepkg >/dev/null 2>&1 && [ "$(id -u)" != 0 ]; then
    A="$WORK/arch"
    mkdir -p "$A"
    tar -C "$ROOT" -czf "$A/$NAME-root.tar.gz" .
    cat > "$A/$NAME.install" <<'EOF'
post_install() {
    command -v update-desktop-database >/dev/null && update-desktop-database -q || true
    command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
}
post_upgrade() { post_install; }
post_remove() { post_install; }
EOF
    cat > "$A/PKGBUILD" <<EOF
# Maintainer: Marek Chromý <marekchromy@seznam.cz>
pkgname=$NAME
pkgver=$VERSION
pkgrel=$RELEASE
pkgdesc='Univerzální stahovač – videa (yt-dlp), soubory, hostingy, torrenty a cloud'
arch=('any')
url='https://github.com/krovak1/stahovac'
license=('MIT')
depends=('python' 'python-pyqt6' 'ffmpeg' 'yt-dlp')
optdepends=('libtorrent-rasterbar: spolehlivé torrenty a magnety (libtorrent)'
            'aria2: rychlé stahování souborů a torrenty'
            'rclone: cloudová úložiště'
            'p7zip: rozbalování RAR a 7z'
            'megatools: stahování z Mega'
            'wl-clipboard: sledování schránky pod Waylandem')
provides=('tv-downloader')
conflicts=('tv-downloader')
replaces=('tv-downloader')
install=$NAME.install
source=("$NAME-root.tar.gz")
noextract=("$NAME-root.tar.gz")
sha256sums=('SKIP')

package() {
    tar -C "\$pkgdir" -xzf "\$srcdir/$NAME-root.tar.gz"
}
EOF
    if (cd "$A" && makepkg -f --nodeps --nocolor > "$A/makepkg.log" 2>&1); then
        cp "$A"/*.pkg.tar.* "$DIST/"
        echo "✔ ARCH/MANJARO: dist/$(basename "$(ls "$A"/*.pkg.tar.* | head -n1)")"
        BUILT=1
    else
        tail -n 25 "$A/makepkg.log"
        echo "✖ Arch/Manjaro balíček se nepodařilo sestavit"
    fi
else
    echo "– Arch/Manjaro přeskočen (chybí makepkg nebo běží jako root: sudo pacman -S base-devel)"
fi

[ "$BUILT" = 1 ] || { echo "Nebyl sestaven žádný balíček."; exit 1; }
echo
echo "Instalace:  sudo dnf install ./dist/*.rpm   |   sudo apt install ./dist/*.deb   |   sudo pacman -U ./dist/*.pkg.tar.zst"
