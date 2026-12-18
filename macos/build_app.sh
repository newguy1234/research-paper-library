#!/bin/bash
# Builds "Paper Library.app" for this repository, installs it in ~/Applications and puts a copy on the Desktop.
# The app is a small launcher: it finds a suitable Python and runs app.py from this folder, so code and data stay here
# (git pull updates the app; re-run this script only if you move the repository).
#
#   macos/build_app.sh              # build, install in ~/Applications, copy to the Desktop
#   macos/build_app.sh --no-desktop # skip the Desktop copy
#   macos/build_app.sh --out DIR    # only build into DIR (no install)
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
NAME="Paper Library"
OUT=""
DESKTOP=1
while [ $# -gt 0 ]; do
  case "$1" in
    --no-desktop) DESKTOP=0 ;;
    --out) OUT="$2"; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

BUILD="$(mktemp -d)"
trap 'rm -rf "$BUILD"' EXIT
APP="$BUILD/$NAME.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources/en.lproj" "$APP/Contents/Resources/zh_CN.lproj" "$APP/Contents/Resources/zh-Hans.lproj"
cp "$HERE/AppIcon.icns" "$APP/Contents/Resources/AppIcon.icns"
VERSION="$(git -C "$REPO" describe --tags --always 2>/dev/null || echo 1.0)"

cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>local.paper-library.app</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleLocalizations</key><array><string>en</string><string>zh_CN</string><string>zh-Hans</string></array>
  <key>LSHasLocalizedDisplayName</key><true/>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
# Finder 在中文系统下显示“论文库”
printf '"CFBundleDisplayName" = "Paper Library";\n"CFBundleName" = "Paper Library";\n' > "$APP/Contents/Resources/en.lproj/InfoPlist.strings"
for d in zh_CN zh-Hans; do
  printf '"CFBundleDisplayName" = "论文库";\n"CFBundleName" = "论文库";\n' > "$APP/Contents/Resources/$d.lproj/InfoPlist.strings"
done

# The launcher. GUI apps get no shell PATH, so it looks for Python itself.
cat > "$APP/Contents/MacOS/launcher" <<'LAUNCHER'
#!/bin/bash
REPO="$(cat "$(dirname "$0")/../Resources/repo_path")"
LOG="$HOME/Library/Logs/Paper Library.log"
mkdir -p "$HOME/Library/Logs"
exec >>"$LOG" 2>&1
echo "=== $(date '+%Y-%m-%d %H:%M:%S') launch"

alert() {
  /usr/bin/osascript -e "display dialog \"$1\" with title \"Paper Library\" buttons {\"OK\"} default button 1 with icon stop" >/dev/null 2>&1
}

if [ ! -f "$REPO/app.py" ]; then
  echo "app.py not found in $REPO"
  alert "Paper Library cannot find its files in:\n$REPO\n\nIf you moved the folder, run macos/build_app.sh again.\n\n论文库找不到程序文件。如果移动过文件夹，请重新运行 macos/build_app.sh。"
  exit 1
fi

check() {  # Python 3.9+ with SQLite FTS5
  "$1" -c 'import sys, sqlite3; assert sys.version_info >= (3, 9); sqlite3.connect(":memory:").execute("create virtual table t using fts5(x)")' 2>/dev/null
}

PY=""
for c in "$PAPERLIB_PYTHON" \
         "$HOME/miniforge3/bin/python3" "$HOME/mambaforge/bin/python3" "$HOME/miniconda3/bin/python3" "$HOME/anaconda3/bin/python3" \
         /opt/miniforge3/bin/python3 /opt/miniconda3/bin/python3 /opt/anaconda3/bin/python3 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
  if [ -n "$c" ] && [ -x "$c" ] && check "$c"; then PY="$c"; break; fi
done
# /usr/bin/python3 只有装了命令行工具才是真的 Python，否则会弹出安装提示
if [ -z "$PY" ] && /usr/bin/xcode-select -p >/dev/null 2>&1 && check /usr/bin/python3; then PY=/usr/bin/python3; fi

if [ -z "$PY" ]; then
  echo "no suitable Python found"
  alert "Paper Library needs Python 3.9 or newer with SQLite FTS5.\nInstall it from python.org or with Homebrew (brew install python), then open the app again.\n\n论文库需要 Python 3.9 或更新版本（含 SQLite FTS5）。请从 python.org 或用 Homebrew 安装后重新打开。"
  exit 1
fi

echo "using $PY ($("$PY" --version 2>&1))"
cd "$REPO" || exit 1
# 在后台运行服务器：启动器立即退出，再次双击时 app.py 会直接打开已运行的页面
nohup "$PY" "$REPO/app.py" >>"$LOG" 2>&1 &
exit 0
LAUNCHER
# 仓库路径单独存成一个文件，启动器读取它，路径里有空格或特殊字符也不用转义
printf '%s' "$REPO" > "$APP/Contents/Resources/repo_path"
chmod +x "$APP/Contents/MacOS/launcher"
codesign --force --sign - "$APP" >/dev/null 2>&1 || true   # ad-hoc signature; harmless if it fails

install_to() {  # $1 = destination folder
  mkdir -p "$1"
  rm -rf "$1/$NAME.app"
  cp -R "$APP" "$1/"
  touch "$1/$NAME.app"
  /System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$1/$NAME.app" >/dev/null 2>&1 || true
  echo "installed: $1/$NAME.app"
}

if [ -n "$OUT" ]; then
  install_to "$OUT"
  exit 0
fi
install_to "$HOME/Applications"
if [ "$DESKTOP" = 1 ]; then
  install_to "$HOME/Desktop"
fi
echo "Double-click \"$NAME\" on your Desktop (or in ~/Applications) to start it. Log: ~/Library/Logs/$NAME.log"
