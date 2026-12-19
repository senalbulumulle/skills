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
for name in hybrid suggest_advanced_prompts team_work_mode team_work_mode_cloud; do
  skill="$CODEX_DIR/skills/$name"
  if [ -f "$skill/.installed-by-hybrid-llms" ]; then
    if cmp -s "$ROOT/integrations/skills/$name/SKILL.md" "$skill/SKILL.md"; then
      if [ -f "$skill/.installed-policy" ] && cmp -s "$ROOT/integrations/skills/$name/agents/openai.yaml" "$skill/agents/openai.yaml"; then
        rm -f "$skill/agents/openai.yaml"
        rmdir "$skill/agents" 2>/dev/null || true
      fi
      rm -f "$skill/SKILL.md"
    fi
    rm -f "$skill/.installed-by-hybrid-llms" "$skill/.installed-policy"
    rmdir "$skill" 2>/dev/null || true
  fi
done
say "codex: removed"

"$PY" "$ROOT/scripts/codex_shell.py" "${ZDOTDIR:-$HOME}/.zshrc"
"$PY" "$ROOT/scripts/codex_shell.py" "${XDG_CONFIG_HOME:-$HOME/.config}/fish/functions/codex.fish"
make -C "$ROOT" uninstall PREFIX="$PREFIX" BINDIR="$PREFIX/bin" >/dev/null
say "removed $BIN (config kept in $HOME/.config/hybrid-llms)"
