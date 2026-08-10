#!/usr/bin/env bash
# model-router-claude 安装脚本
# 用法:
#   curl -fsSL https://raw.githubusercontent.com/lucianwong/model-router/main/claude-code/install.sh | bash
#   curl -fsSL ... | bash -s -- --yes      # 无人值守
#   curl -fsSL ... | bash -s -- --dry-run  # 仅预览
set -euo pipefail

YES=0
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y) YES=1 ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

BIN_DIR="${MODEL_ROUTER_BIN_DIR:-$HOME/.local/bin}"
BIN_NAME="model-router-claude"
RAW_BASE="https://raw.githubusercontent.com/lucianwong/model-router/main/claude-code"

say() { printf '%s\n' "$*"; }
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    printf '[dry-run]'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

confirm() {
  [ "$YES" -eq 1 ] && return 0
  printf '%s [y/N] ' "$1"
  read -r ans
  [ "$ans" = "y" ] || [ "$ans" = "Y" ]
}

say "== model-router-claude 安装 =="

# 1. python3 检查
if ! command -v python3 >/dev/null 2>&1; then
  say "❌ 未找到 python3（需要 >= 3.9）。请先安装: https://www.python.org/"
  exit 1
fi
PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
say "✅ python3 $PY_VER"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || {
  say "❌ python3 版本需 >= 3.9（当前 $PY_VER）"; exit 1; }

# 2. claude 检查（仅提示）
if command -v claude >/dev/null 2>&1; then
  say "✅ 检测到 claude: $(command -v claude)"
else
  say "⚠️  未检测到 claude CLI。可先安装 claude code：https://docs.anthropic.com/en/docs/claude-code"
fi

# 3. 安装
say "安装到 $BIN_DIR/$BIN_NAME"
if [ "$DRY_RUN" -eq 0 ]; then
  confirm "确认安装？" || { say "已取消。"; exit 0; }
fi
run mkdir -p "$BIN_DIR"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-install.sh}")" 2>/dev/null && pwd || true)"
if [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/model-router-claude.py" ]; then
  run cp "$SCRIPT_DIR/model-router-claude.py" "$BIN_DIR/$BIN_NAME"
else
  say "本地脚本不存在，从 GitHub 下载..."
  run curl -fsSL "$RAW_BASE/model-router-claude.py" -o "$BIN_DIR/$BIN_NAME"
fi
run chmod +x "$BIN_DIR/$BIN_NAME"

# 4. PATH 检查
case ":$PATH:" in
  *":$BIN_DIR:"*) say "✅ $BIN_DIR 已在 PATH 中" ;;
  *) say "⚠️  $BIN_DIR 不在 PATH 中，请将以下行加入 ~/.zshrc 或 ~/.bashrc:"
     say "     export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac

say ""
say "🎉 安装完成。快速开始:"
say "   $BIN_NAME models"
say "   $BIN_NAME set --main opus --sub sonnet"
say "   $BIN_NAME status"
