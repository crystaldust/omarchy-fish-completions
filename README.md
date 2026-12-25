# omarchy-fish-completions (Fisher and omafish edition)

Fast `Tab` completions and live inline gray command-tree predictions (`omarchy th[eme]`, `omarchy theme se[t]`, `omarchy theme set Tok[yo\ Night]`) for [Omarchy](https://omarchy.org) in Fish 4.x.

> Looking for the standalone generator and Omarchy `post-update` hook installer? Switch to the [`main` branch](../../tree/main).

## Features

- **Full command-tree coverage:** Compiles `omarchy commands --json` and `/usr/bin/omarchy` group descriptions into a cached single-dispatch Fish completion table under `$XDG_CACHE_HOME/omarchy/`, covering nested subcommands, inline subcommands (`omarchy bar`, `omarchy models`, `omarchy dock`, etc.), and aliases (`omarchy up`, `omarchy screenshot`, etc.) while hiding `# omarchy:hidden=true` internals.
- **Automatic mtime cache refresh:** Recompiles automatically whenever `/usr/bin/omarchy` or its `bin/` directory timestamp changes, requiring no manual `post-update` hook.
- **Live inline gray predictions:** Syncs Fish's static completion table to the active `omarchy` command prefix at token boundaries so subcommands, flags, enum choices, and dynamic values predict inline in gray even before they appear in your Fish history.
- **Live dynamic values:** Completes and predicts installed themes (with proper escaping for multi-word names like `Tokyo Night`), fonts, icon sets, bar and shell plugins, Hyprland monitors (`--monitor`), kernels, locales, hook types, `omarchy refresh config` paths, and installed packages (`omarchy pkg drop`).
- **Safe across platforms:** Acts as a silent no-op on machines without `omarchy` (such as macOS) and during non-interactive Fisher installs.

## Installation

Install with [Fisher](https://github.com/jorgebucaran/fisher):

```fish
fisher install crystaldust/omarchy-fish-completions@omafish
```

## Configuration

To keep `Tab` completions enabled while disabling the interactive `conf.d` keybinding sync for inline gray command-tree predictions, add to `~/.config/fish/config.fish`:

```fish
set -g omarchy_fish_autosuggest 0
```

## Testing

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
