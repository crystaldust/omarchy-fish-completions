# omarchy-fish-completions

Fast `Tab` completions and **live inline gray command-tree predictions** (`omarchy th[eme]`, `omarchy theme se[t]`, `omarchy theme set Tok[yo\ Night]`) for [Omarchy](https://omarchy.org) in Fish 4.x.

> Looking for the pure [Fisher](https://github.com/jorgebucaran/fisher) / [`omafish`](https://github.com/crmne/omafish) plugin edition? Check out the [`omafish` branch](../../tree/omafish).

## Features

- **Full command-tree coverage:** Compiles `omarchy commands --json` and `/usr/bin/omarchy` group descriptions into a fast single-dispatch Fish completion script covering all visible subcommands (up to 6 levels deep), inline subcommands (`omarchy bar`, `omarchy models`, `omarchy dock`, etc.), and aliases (`omarchy up`, `omarchy screenshot`, etc.) while omitting `# omarchy:hidden=true` internals.
- **Live inline gray predictions (beyond history):** Fish normally skips conditional (`-n`) and subshell (`(...)`) completion rules in its background autosuggester. `conf.d/omarchy-autosuggest.fish` syncs Fish's static completion table to the active `omarchy` prefix at token boundaries so commands, flags, choices, and live values predict inline in gray even before they exist in your Fish history.
- **Live dynamic values:** Completes and predicts installed themes (with proper escaping for multi-word names like `Tokyo Night`), fonts, icon sets, bar/shell plugins, Hyprland monitors (`--monitor`), kernels, locales, hook types, `omarchy refresh config` paths, and installed packages (`omarchy pkg drop`). Official 16k-package `pacman` repo lookups (`omarchy pkg add`) stay `Tab`-only so typing never stutters.
- **Automatic updates:** Installs an Omarchy `post-update` hook (`~/.config/omarchy/hooks/post-update.d/sync-omarchy-fish-completions`) so completions refresh automatically after every `omarchy update`.

## Installation

```bash
git clone https://github.com/crystaldust/omarchy-fish-completions.git
cd omarchy-fish-completions
./install.sh
```

Open a new Fish terminal (or run `source ~/.config/fish/completions/omarchy.fish; source ~/.config/fish/conf.d/omarchy-autosuggest.fish` in an existing session).

## Configuration

To keep `Tab` completions enabled while disabling the interactive `conf.d` keybinding sync for inline gray command-tree predictions, add to `~/.config/fish/config.fish`:

```fish
set -g omarchy_fish_autosuggest 0
```

## Uninstall

```bash
./uninstall.sh
```

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
