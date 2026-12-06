#!/bin/sh
# uninstall.sh - remove hybrid-llms registrations from Codex,
# stop the managed engine, and remove the binary. Keeps ~/.config/hybrid-llms/config.
#
# Usage: scripts/uninstall.sh [--prefix DIR]
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PREFIX="$HOME/.local"
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX=$2; shift 2 ;;
    *) echo "uninstall.sh: unknown option $1" >&2; exit 2 ;;
  esac
done
say() { printf '==> %s\n' "$*"; }
PY=python3
HELPER="$ROOT/scripts/hybrid_config.py"
BIN="$PREFIX/bin/hybrid-llms"

[ -x "$BIN" ] && "$BIN" -q engine stop >/dev/null 2>&1 || true

CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
[ -f "$CODEX_DIR/config.toml" ] && "$PY" "$HELPER" codex-remove "$CODEX_DIR/config.toml"
rm -f "$CODEX_DIR/skills/hybrid/SKILL.md"
rmdir "$CODEX_DIR/skills/hybrid" 2>/dev/null || true
[ -f "$CODEX_DIR/AGENTS.md" ] && "$PY" "$HELPER" block-remove "$CODEX_DIR/AGENTS.md"
say "codex: removed"

rm -f "$BIN"
say "removed $BIN (config kept in $HOME/.config/hybrid-llms)"
