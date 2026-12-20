#!/bin/sh
# install.sh - build hybrid-llms and register its MCP server with Codex.
#
# Usage: scripts/install.sh [--prefix DIR] [--only codex] [--no-build] [--codex-shell zsh|fish]
#
# Each CLI is configured only if it is installed (or its config folder exists).
# Files that get edited are backed up as *.bak first. Undo with scripts/uninstall.sh.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PREFIX="$HOME/.local"
BUILD=1
SHELL_INTEGRATION=

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX=$2; shift 2 ;;
    --only) [ "$2" = codex ] || { echo "only codex is supported" >&2; exit 2; }; shift 2 ;;
    --codex-shell)
      case "${2:-}" in
        zsh|fish) SHELL_INTEGRATION=$2 ;;
        *) echo "supported shells: zsh, fish" >&2; exit 2 ;;
      esac
      shift 2 ;;
    --no-build) BUILD=0; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "install.sh: unknown option $1" >&2; exit 2 ;;
  esac
done

have() { command -v "$1" >/dev/null 2>&1; }
say() { printf '==> %s\n' "$*"; }

BIN="$PREFIX/bin/hybrid-llms"
PY=python3
have "$PY" || { echo "install.sh: python3 is required to edit CLI configs" >&2; exit 1; }
HELPER="$ROOT/scripts/hybrid_config.py"

if [ "$BUILD" = 1 ]; then
  say "building"
  make -C "$ROOT" >/dev/null
  make -C "$ROOT" install PREFIX="$PREFIX" >/dev/null
fi
[ -x "$BIN" ] || { echo "install.sh: $BIN not found (build first or drop --no-build)" >&2; exit 1; }
say "installed $BIN"
if [ -x "$PREFIX/bin/hybrid-ui" ]; then
  say "run $PREFIX/bin/hybrid-ui to serve the dashboard at http://localhost:8000/"
  say "open http://localhost:8000/#models to discover and manage local models"
fi

CFG_DIR="$HOME/.config/hybrid-llms"
if [ ! -f "$CFG_DIR/config" ]; then
  mkdir -p "$CFG_DIR"
  cp "$ROOT/config.example" "$CFG_DIR/config"
  say "wrote default config $CFG_DIR/config"
else
  say "kept existing config $CFG_DIR/config"
fi

case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) say "note: add $PREFIX/bin to PATH" ;; esac

# ---------- Codex ----------
if have codex || [ -d "${CODEX_HOME:-$HOME/.codex}" ]; then
  CODEX_DIR="${CODEX_HOME:-$HOME/.codex}"
  for name in hybrid suggest_advanced_prompts team_work_mode team_work_mode_cloud; do
    skill="$CODEX_DIR/skills/$name"
    # Upgrade the original cloud command only when our installed copy is unmodified.
    if [ ! -e "$skill/SKILL.md" ] || {
      [ "$name" = team_work_mode_cloud ] && [ -f "$skill/.installed-by-hybrid-llms" ] &&
      "$PY" -c 'import hashlib, sys
digest = hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest()
sys.exit(digest != "990d95d8255a37a011d90b13a7e66fa368e265f2593966b1afc004fc9ab38e45")' "$skill/SKILL.md"
    }; then
      mkdir -p "$skill"
      install -m 0644 "$ROOT/integrations/skills/$name/SKILL.md" "$skill/SKILL.md"
      if [ -f "$ROOT/integrations/skills/$name/agents/openai.yaml" ] && [ ! -e "$skill/agents/openai.yaml" ]; then
        mkdir -p "$skill/agents"
        install -m 0644 "$ROOT/integrations/skills/$name/agents/openai.yaml" "$skill/agents/openai.yaml"
        touch "$skill/.installed-policy"
      fi
      touch "$skill/.installed-by-hybrid-llms"
    fi
  done
  "$PY" "$HELPER" codex-add "$CODEX_DIR/config.toml" "$BIN"
  say "codex: registered the hybrid MCP server in $CODEX_DIR/config.toml"
fi

if [ -n "$SHELL_INTEGRATION" ]; then
  have tmux || { echo "Install tmux to enable the interactive hybrid display" >&2; exit 1; }
  [ -x "$PREFIX/bin/hybrid-codex" ] && [ -x "$PREFIX/bin/hybrid-tui" ] || exit 1
  case "$SHELL_INTEGRATION" in
    zsh) shell_config="${ZDOTDIR:-$HOME}/.zshrc" ;;
    fish) shell_config="${XDG_CONFIG_HOME:-$HOME/.config}/fish/functions/codex.fish" ;;
  esac
  "$PY" "$ROOT/scripts/codex_shell.py" "$shell_config" "$PREFIX/bin/hybrid-codex"
  say "enabled the hybrid display for interactive $SHELL_INTEGRATION sessions"
fi

say "done. Restart open Codex sessions to load the hybrid MCP server"
say "check the setup any time with: hybrid-llms status"
