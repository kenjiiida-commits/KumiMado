#!/bin/bash
# くみ窓のDEBパッケージを作るスクリプト
# 使い方：kumimadoフォルダで  bash build_deb.sh
set -e

NAME=kumimado
VERSION=$(grep -oP 'APP_VERSION = "\K[^"]+' kumimado.py)
BUILD=build/${NAME}_${VERSION}_all
LIB=$BUILD/usr/lib/$NAME

rm -rf "$BUILD"
mkdir -p "$BUILD/DEBIAN" "$LIB" "$BUILD/usr/bin" \
         "$BUILD/usr/share/applications" \
         "$BUILD/usr/share/icons/hicolor/scalable/apps" \
         "$BUILD/usr/share/polkit-1/actions" \
         "$BUILD/usr/share/doc/$NAME"

# 本体
install -m 644 kumimado.py sysinfo.py parts.py admin.py report.py devices.py bench.py checkup.py display.py history.py card.py battery.py support.py cpus.json "$LIB/"
install -m 755 kumimado_helper.py "$LIB/"

# 起動用のコマンド
cat > "$BUILD/usr/bin/$NAME" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/lib/kumimado/kumimado.py "$@"
EOF
chmod 755 "$BUILD/usr/bin/$NAME"

# メニューに出すための設定
cat > "$BUILD/usr/share/applications/$NAME.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=くみ窓
Name[en]=KumiMado
Comment=パソコンの中身（CPU・メモリ・GPU・SSDなど）を日本語で表示
Exec=kumimado
Icon=kumimado
Terminal=false
Categories=System;Monitor;
StartupWMClass=kumimado
StartupNotify=true
Keywords=CPU;GPU;メモリ;温度;自作PC;
EOF

install -m 644 packaging/kumimado.svg "$BUILD/usr/share/icons/hicolor/scalable/apps/$NAME.svg"

# パスワードを聞くときの説明（polkit）
cat > "$BUILD/usr/share/polkit-1/actions/io.github.kenjiiida-commits.kumimado.policy" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE policyconfig PUBLIC "-//freedesktop//DTD PolicyKit Policy Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/PolicyKit/1/policyconfig.dtd">
<policyconfig>
  <vendor>くみ窓</vendor>
  <action id="io.github.kenjiiida-commits.kumimado.helper">
    <description>Read memory slot and drive health information</description>
    <description xml:lang="ja">メモリのスロット情報とSSD/HDDの健康状態を読む</description>
    <message>KumiMado needs your password to read memory and drive details (read only).</message>
    <message xml:lang="ja">くみ窓が、メモリとSSD/HDDの詳しい情報を読むためにパスワードが必要です（読むだけで、何も変更しません）。</message>
    <defaults>
      <allow_any>auth_admin</allow_any>
      <allow_inactive>auth_admin</allow_inactive>
      <allow_active>auth_admin_keep</allow_active>
    </defaults>
    <annotate key="org.freedesktop.policykit.exec.path">/usr/lib/kumimado/kumimado_helper.py</annotate>
  </action>
</policyconfig>
EOF

install -m 644 LICENSE "$BUILD/usr/share/doc/$NAME/copyright"

# ※ App Center は control の日本語を文字化けさせるので、ここは英語（ASCII）で書く
SIZE=$(du -sk "$BUILD/usr" | cut -f1)
cat > "$BUILD/DEBIAN/control" <<EOF
Package: $NAME
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3, python3-pyside6.qtwidgets, python3-pyside6.qtgui, python3-pyside6.qtcore, pciutils, usbutils, dmidecode, pkexec | policykit-1
Recommends: smartmontools, libnotify-bin
Maintainer: 飯田顕治 <kenjiiida-commits@users.noreply.github.com>
Homepage: https://github.com/kenjiiida-commits/KumiMado
Description: Japanese hardware information viewer for Ubuntu (like CPU-Z)
 KumiMado shows CPU, motherboard, memory, GPU, storage and sensor
 information in Japanese. It also has a CPU list with socket compatibility
 check and price links, drive health (SMART) and report export.
EOF

fakeroot dpkg-deb --build --root-owner-group "$BUILD" "build/${NAME}_${VERSION}_all.deb" 2>/dev/null \
  || dpkg-deb --build --root-owner-group "$BUILD" "build/${NAME}_${VERSION}_all.deb"
echo "できました：build/${NAME}_${VERSION}_all.deb"
