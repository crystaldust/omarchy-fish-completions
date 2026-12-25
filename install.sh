#!/bin/bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPTS_DIR="$HOME/.config/omarchy/scripts"
GENERATOR_DEST="$SCRIPTS_DIR/generate-omarchy-fish-completions.py"
HOOK_SRC="$REPO_DIR/hooks/sync-omarchy-fish-completions"

mkdir -p "$SCRIPTS_DIR"
install -m 0755 "$REPO_DIR/scripts/generate-omarchy-fish-completions.py" "$GENERATOR_DEST"

"$GENERATOR_DEST"

if command -v omarchy >/dev/null 2>&1; then
  omarchy hook install post-update "$HOOK_SRC" >/dev/null 2>&1 || {
    mkdir -p "$HOME/.config/omarchy/hooks/post-update.d"
    install -m 0755 "$HOOK_SRC" "$HOME/.config/omarchy/hooks/post-update.d/sync-omarchy-fish-completions"
  }
else
  mkdir -p "$HOME/.config/omarchy/hooks/post-update.d"
  install -m 0755 "$HOOK_SRC" "$HOME/.config/omarchy/hooks/post-update.d/sync-omarchy-fish-completions"
fi

echo "Installed Omarchy Fish completions, inline autosuggestions, and post-update hook."
echo "Open a new Fish terminal or run:"
echo "  source ~/.config/fish/completions/omarchy.fish; source ~/.config/fish/conf.d/omarchy-autosuggest.fish"
