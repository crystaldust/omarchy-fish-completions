#!/bin/bash
set -euo pipefail

rm -f "$HOME/.config/omarchy/scripts/generate-omarchy-fish-completions.py"
rm -f "$HOME/.config/omarchy/hooks/post-update.d/sync-omarchy-fish-completions"
rm -f "$HOME/.config/fish/completions/omarchy.fish"
rm -f "$HOME/.config/fish/conf.d/omarchy-autosuggest.fish"

echo "Removed Omarchy Fish completions, inline autosuggestions, and post-update hook."
