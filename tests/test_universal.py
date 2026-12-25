"""Tests for the universal Omarchy Fish completions and inline autosuggestion generator."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "scripts/generate-omarchy-fish-completions.py"
FISH = shutil.which("fish")


def write_synthetic_omarchy(bin_dir: Path) -> Path:
    payload = {
        "commands": [
            {
                "route": "omarchy theme set",
                "routes": ["omarchy theme set"],
                "group": "theme",
                "name": "set",
                "summary": "Apply an installed theme",
                "args": "<theme-name>",
                "aliases": [],
                "hidden": False,
            },
            {
                "route": "omarchy update",
                "routes": ["omarchy update"],
                "group": "update",
                "name": "",
                "summary": "Update Omarchy and system packages",
                "args": "[--channel stable|rc|edge|dev]",
                "aliases": ["omarchy up"],
                "hidden": False,
            },
            {
                "route": "omarchy secret-internal",
                "routes": ["omarchy secret-internal"],
                "group": "secret",
                "name": "internal",
                "summary": "Hidden internal helper",
                "args": "",
                "aliases": [],
                "hidden": True,
            },
            {
                "route": "omarchy bar",
                "routes": ["omarchy bar"],
                "group": "bar",
                "name": "",
                "summary": "Configure the top bar",
                "args": "use <id> | position [top|bottom|left|right]",
                "aliases": [],
                "hidden": False,
            },
            {
                "route": "omarchy hyprland monitor scaling",
                "routes": ["omarchy hyprland monitor scaling"],
                "group": "hyprland",
                "name": "monitor-scaling",
                "summary": "Adjust display scaling",
                "args": "[--monitor NAME] <up|down>",
                "aliases": [],
                "hidden": False,
            },
        ]
    }
    payload_json = json.dumps(payload)
    script = f"""#!/bin/sh
GROUP_DESCRIPTIONS_STUB='
GROUP_DESCRIPTIONS[theme]="Theme management"
GROUP_DESCRIPTIONS[bar]="Bar layout and widgets"
'
if [ "$1" = "commands" ] && [ "$2" = "--json" ]; then
    cat <<'JSON'
{payload_json}
JSON
    exit 0
fi
if [ "$1" = "theme" ] && [ "$2" = "list" ]; then
    printf 'Tokyo Night\\nCatppuccin\\n'
    exit 0
fi
exit 0
"""
    omarchy_bin = bin_dir / "omarchy"
    omarchy_bin.write_text(script, encoding="utf-8")
    # Include literal GROUP_DESCRIPTIONS lines at column 0 for group description extraction.
    with omarchy_bin.open("a", encoding="utf-8") as fh:
        fh.write('\n# GROUP_DESCRIPTIONS table:\n# (parsed only at line start when present)\n')
    omarchy_bin.chmod(0o755)
    return omarchy_bin


@unittest.skipUnless(FISH, "fish shell is required")
class UniversalGeneratorTests(unittest.TestCase):
    def generate_pair(self, tmp: Path) -> tuple[Path, Path, Path]:
        bin_dir = tmp / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        write_synthetic_omarchy(bin_dir)

        comp_out = tmp / "fish/completions/omarchy.fish"
        conf_out = tmp / "fish/conf.d/omarchy-autosuggest.fish"

        env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
        res = subprocess.run(
            [
                sys.executable,
                str(GENERATOR),
                "--out",
                str(comp_out),
                "--autosuggest-out",
                str(conf_out),
                "--quiet",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(comp_out.is_file())
        self.assertTrue(conf_out.is_file())
        return bin_dir, comp_out, conf_out

    def test_noninteractive_fisher_sourcing_completes(self) -> None:
        self.assertTrue(GENERATOR.is_file(), f"Missing generator: {GENERATOR}")
        with tempfile.TemporaryDirectory() as td:
            _, comp_out, conf_out = self.generate_pair(Path(td))
            conf_text = conf_out.read_text(encoding="utf-8")
            self.assertNotIn("/home/", conf_text)

            for target in (comp_out, conf_out):
                syntax = subprocess.run(
                    [FISH, "--no-execute", str(target)],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(syntax.returncode, 0, syntax.stderr)

            res = subprocess.run(
                [
                    FISH,
                    "--no-config",
                    "-c",
                    'function install_plugin; source "$argv[1]"; echo completed; end; install_plugin "$argv[1]"',
                    str(conf_out),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), "completed")

    def test_generated_completions_cover_subcommands_aliases_hidden_and_flags(self) -> None:
        self.assertTrue(GENERATOR.is_file(), f"Missing generator: {GENERATOR}")
        with tempfile.TemporaryDirectory() as td:
            bin_dir, comp_out, _ = self.generate_pair(Path(td))
            env = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
            fish_probe = """
                source "$argv[1]"
                echo "=== ROOT ==="
                complete --do-complete "omarchy "
                echo "=== BAR ==="
                complete --do-complete "omarchy bar "
                echo "=== BAR_POS ==="
                complete --do-complete "omarchy bar position "
                echo "=== THEME_SET ==="
                complete --do-complete "omarchy theme set "
                echo "=== SCALING_FLAGS ==="
                complete --do-complete "omarchy hyprland monitor scaling --"
            """
            res = subprocess.run(
                [FISH, "--no-config", "-c", fish_probe, str(comp_out)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            sections: dict[str, str] = {}
            cur_sec = ""
            for line in res.stdout.splitlines():
                if line.startswith("=== ") and line.endswith(" ==="):
                    cur_sec = line[4:-4]
                    sections[cur_sec] = ""
                else:
                    sections[cur_sec] = sections.get(cur_sec, "") + line + "\n"

            self.assertIn("theme\t", sections["ROOT"])
            self.assertIn("update\t", sections["ROOT"])
            self.assertIn("up\t", sections["ROOT"])
            self.assertIn("commands\t", sections["ROOT"])
            self.assertNotIn("secret-internal", sections["ROOT"])
            self.assertNotIn("secret", sections["ROOT"])

            self.assertIn("use\t", sections["BAR"])
            self.assertIn("position\t", sections["BAR"])
            self.assertIn("top", sections["BAR_POS"])
            self.assertIn("bottom", sections["BAR_POS"])
            self.assertIn("Tokyo Night", sections["THEME_SET"])
            self.assertIn("--monitor", sections["SCALING_FLAGS"])
            self.assertIn("--help", sections["SCALING_FLAGS"])

    def test_opt_out_and_missing_omarchy_skip_bindings(self) -> None:
        self.assertTrue(GENERATOR.is_file(), f"Missing generator: {GENERATOR}")
        with tempfile.TemporaryDirectory() as td:
            bin_dir, _, conf_out = self.generate_pair(Path(td))
            # 1. Opt-out variable omarchy_fish_autosuggest=0
            env_with_omarchy = dict(os.environ, PATH=f"{bin_dir}:{os.environ.get('PATH', '')}")
            res_optout = subprocess.run(
                [
                    FISH,
                    "--no-config",
                    "-i",
                    "-c",
                    'set -g omarchy_fish_autosuggest 0; fish_default_key_bindings; source "$argv[1]"; '
                    'if functions -q __omarchy_install_autosuggest_bindings; __omarchy_install_autosuggest_bindings; end; '
                    'bind --user space 2>/dev/null || true',
                    str(conf_out),
                ],
                env=env_with_omarchy,
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_optout.returncode, 0, res_optout.stderr)
            self.assertNotIn("__omarchy_autosuggest_", res_optout.stdout)

            # 2. Missing `omarchy` binary on PATH (e.g. macOS)
            isolated_bin = Path(td) / "no_omarchy_bin"
            isolated_bin.mkdir(parents=True, exist_ok=True)
            (isolated_bin / "fish").symlink_to(Path(FISH).resolve())
            res_missing = subprocess.run(
                [
                    str(isolated_bin / "fish"),
                    "--no-config",
                    "-i",
                    "-c",
                    'fish_default_key_bindings; source "$argv[1]"; '
                    'if functions -q __omarchy_install_autosuggest_bindings; __omarchy_install_autosuggest_bindings; end; '
                    'bind --user space 2>/dev/null || true',
                    str(conf_out),
                ],
                env={"PATH": str(isolated_bin), "HOME": td},
                capture_output=True,
                text=True,
            )
            self.assertEqual(res_missing.returncode, 0, res_missing.stderr)
            self.assertNotIn("__omarchy_autosuggest_", res_missing.stdout)


if __name__ == "__main__":
    unittest.main()
