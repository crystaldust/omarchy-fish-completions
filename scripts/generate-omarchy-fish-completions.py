#!/usr/bin/env python3
"""Generate Fish shell completions and live inline autosuggestions for the `omarchy` CLI."""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

DEFAULT_OUT = Path.home() / ".config/fish/completions/omarchy.fish"
DEFAULT_AUTOSUGGEST_OUT = Path.home() / ".config/fish/conf.d/omarchy-autosuggest.fish"
OMARCHY_ROUTER = Path("/usr/bin/omarchy")

# Flags across Omarchy commands that consume a following token when not passed as `--flag=val`.
KNOWN_VALUE_FLAGS: dict[str, str] = {
    "--action": "none",
    "--after": "none",
    "--agent": "agents",
    "--app-id": "none",
    "--app-name": "none",
    "--channel": "choices:stable|rc|edge|dev",
    "--codepoint": "none",
    "--config": "files",
    "--dir": "dirs",
    "--directory": "dirs",
    "--dns": "none",
    "--except": "agents",
    "--exec": "none",
    "--font": "files",
    "--gateway": "none",
    "--image": "files",
    "--initramfs": "files",
    "--keys": "none",
    "--language": "languages",
    "--local-model": "none",
    "--monitor": "monitors",
    "--out": "files",
    "--prefer": "kernels",
    "--prompt": "none",
    "--prompt-file": "files",
    "--provider": "choices:fireworks|openrouter|deepseek|minimax|synthetic|zai",
    "--reauth": "none",
    "--session": "none",
    "--set": "none",
    "--size": "none",
    "--theme": "themes",
    "--timeout": "none",
    "-g": "none",
    "-i": "none",
    "-n": "none",
    "-r": "none",
    "-t": "none",
    "-u": "choices:low|normal|critical",
}

AGENT_HARNESS_CHOICES = [
    "agy",
    "amp",
    "claude",
    "codex",
    "copilot",
    "crush",
    "cursor",
    "cursor-agent",
    "deepseek",
    "devin",
    "dsh",
    "fireworks",
    "freebuff",
    "grok",
    "hermes",
    "kilo",
    "kimi",
    "local",
    "mcode",
    "minimax",
    "muse",
    "omp",
    "opencode",
    "openclaw",
    "openrouter",
    "ori",
    "pi",
    "qwen",
    "synthetic",
    "zai",
]


def load_group_descriptions(router_path: Path) -> dict[str, str]:
    descs: dict[str, str] = {}
    if not router_path.is_file():
        return descs
    pattern = re.compile(r'^GROUP_DESCRIPTIONS\[([a-zA-Z0-9_-]+)\]="([^"]*)"')
    for line in router_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = pattern.match(line.strip())
        if m:
            descs[m.group(1)] = m.group(2)
    return descs


def load_omarchy_commands(omarchy_bin: str) -> list[dict]:
    out = subprocess.check_output([omarchy_bin, "commands", "--json"], text=True, timeout=3)
    data = json.loads(out)
    cmds = list(data.get("commands", []))
    cmds.append(
        {
            "route": "omarchy commands",
            "routes": ["omarchy commands"],
            "group": "commands",
            "name": "commands",
            "summary": "List all Omarchy commands",
            "args": "[--all] [--json] [--markdown] [--check]",
            "aliases": [],
            "hidden": False,
        }
    )
    return cmds


def split_top_level_pipes(text: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth_sq = 0
    depth_ang = 0
    in_quotes = False
    for ch in text:
        if ch == '"':
            in_quotes = not in_quotes
            cur.append(ch)
        elif not in_quotes and ch == "[":
            depth_sq += 1
            cur.append(ch)
        elif not in_quotes and ch == "]":
            depth_sq = max(0, depth_sq - 1)
            cur.append(ch)
        elif not in_quotes and ch == "<":
            depth_ang += 1
            cur.append(ch)
        elif not in_quotes and ch == ">":
            depth_ang = max(0, depth_ang - 1)
            cur.append(ch)
        elif not in_quotes and depth_sq == 0 and depth_ang == 0 and ch == "|":
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def unwrap_outer_branch_group(args: str) -> str:
    s = args.strip()
    if len(s) < 3:
        return s
    if (s[0] == "<" and s[-1] == ">") or (s[0] == "[" and s[-1] == "]"):
        open_ch, close_ch = s[0], s[-1]
        depth = 0
        for idx, ch in enumerate(s):
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
                if depth == 0 and idx != len(s) - 1:
                    return s
        inner = s[1:-1].strip()
        if "|" in inner and " " in inner:
            return inner
    return s


def tokenize_branch(branch: str) -> list[str]:
    """Tokenize a single branch keeping bracketed groups `[...]` and `<...>` intact."""
    tokens: list[str] = []
    cur: list[str] = []
    depth_sq = 0
    depth_ang = 0
    in_quotes = False
    for ch in branch.strip():
        if ch == '"':
            in_quotes = not in_quotes
            cur.append(ch)
        elif not in_quotes and ch == "[":
            depth_sq += 1
            cur.append(ch)
        elif not in_quotes and ch == "]":
            depth_sq = max(0, depth_sq - 1)
            cur.append(ch)
        elif not in_quotes and ch == "<":
            depth_ang += 1
            cur.append(ch)
        elif not in_quotes and ch == ">":
            depth_ang = max(0, depth_ang - 1)
            cur.append(ch)
        elif not in_quotes and depth_sq == 0 and depth_ang == 0 and ch.isspace():
            if cur:
                tokens.append("".join(cur))
                cur = []
        else:
            cur.append(ch)
    if cur:
        tokens.append("".join(cur))
    return tokens


def is_clean_choice_word(word: str) -> bool:
    w = word.rstrip(".")
    if not w or ".." in word:
        return False
    return bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._+-]*", w))


def classify_placeholder(route: str, raw_token: str) -> tuple[list[str], str | None, bool, bool]:
    """
    Classify a positional token `<...>` or `[...]`.
    Returns: (literal_choices, dynamic_provider, allow_files, is_variadic)
    """
    t = raw_token.strip()
    variadic = "..." in t
    t_clean = t.rstrip(".")
    if (t_clean.startswith("[") and t_clean.endswith("]")) or (
        t_clean.startswith("<") and t_clean.endswith(">")
    ):
        inner = t_clean[1:-1].strip()
    else:
        inner = t_clean

    inner_no_dots = inner.rstrip(".")

    if "|" in inner_no_dots and "--" not in inner_no_dots:
        parts = [p.strip().rstrip(".") for p in inner_no_dots.split("|")]
        lower_parts = [p.lower() for p in parts]
        if any(
            k in p
            for p in lower_parts
            for k in ("file", "dir", "path", ".html", ".png", "uri")
        ):
            if "theme" in route or "name" in lower_parts:
                return ([], "themes_or_dirs", True, variadic)
            return ([], None, True, variadic)
        choices = [
            p
            for p in parts
            if (
                is_clean_choice_word(p)
                and p.upper() != p
            )
            or p
            in (
                "0",
                "90",
                "180",
                "270",
                "2.4",
                "5",
                "6",
                "75",
                "150",
                "DHCP",
                "Cloudflare",
                "Google",
                "AliDNS",
                "Custom",
            )
        ]
        filtered = [c for c in choices if c not in ("account", "recipe", "control", "NUMBER")]
        if filtered:
            return (filtered, None, False, variadic)

    low = inner_no_dots.lower()

    if "theme" in low and "dir" not in low:
        return ([], "themes", False, variadic)
    if low in ("font-name", "font"):
        return ([], "fonts", False, variadic)
    if "icon-set" in low:
        return ([], "icons", False, variadic)
    if low in ("kernel",):
        return ([], "kernels", False, variadic)
    if low in ("monitor",):
        return ([], "monitors", False, variadic)
    if low in ("code",) and ("language" in route or "region" in route):
        return ([], "languages", False, variadic)
    if low in ("source-id", "id") and (route.startswith("plugin") or route.startswith("bar")):
        return ([], "plugins", False, variadic)
    if low == "placement":
        return (["left", "center", "right"], None, False, variadic)
    if low in ("package", "packages"):
        if any(k in route for k in ("drop", "present", "remove")):
            return ([], "installed_pkgs", False, True)
        if "aur" in route:
            return ([], None, False, True)
        return ([], "repo_pkgs", False, True)
    if route == "hook install" and low == "type":
        return ([], "hook_types", False, False)
    if route == "hook" and low == "name":
        return ([], "hook_types", False, False)
    if route == "refresh config" and "config" in low:
        return ([], "refresh_configs", False, False)
    if low in ("agent", "harness") or (low == "agent" and "ai cli" in route):
        return (AGENT_HARNESS_CHOICES, None, False, variadic)
    if low == "backend" and "dictation" in route:
        return (["superwhisper", "voxtype", "hex"], None, False, variadic)
    if any(
        k in low
        for k in (
            "file",
            "path",
            "folder",
            "dir",
            "media",
            "image",
            "svg",
        )
    ):
        return ([], None, True, variadic)

    return ([], None, False, variadic)


class NodeSpec:
    def __init__(self) -> None:
        self.subcommands: dict[str, str] = {}
        self.flags: dict[str, str] = {}
        self.positional: dict[int, tuple[list[str], set[str], bool]] = {}
        self.variadic_from: int | None = None

    def add_subcommand(self, word: str, desc: str, overwrite: bool = False) -> None:
        if not word or word.startswith("-"):
            return
        if overwrite or word not in self.subcommands or not self.subcommands[word]:
            self.subcommands[word] = desc

    def add_flag(self, flag: str, desc: str = "") -> None:
        if not flag.startswith("-") or flag == "--":
            return
        if flag not in self.flags or (desc and not self.flags[flag]):
            self.flags[flag] = desc

    def add_positional(
        self,
        idx: int,
        choices: list[str],
        provider: str | None,
        allow_files: bool,
        variadic: bool,
    ) -> None:
        cur_choices, cur_provs, cur_files = self.positional.get(idx, ([], set(), False))
        for ch in choices:
            if ch not in cur_choices:
                cur_choices.append(ch)
        if provider:
            cur_provs.add(provider)
        cur_files = cur_files or allow_files
        self.positional[idx] = (cur_choices, cur_provs, cur_files)
        if variadic:
            if self.variadic_from is None or idx < self.variadic_from:
                self.variadic_from = idx


def extract_flags_from_text(text: str, node: NodeSpec) -> None:
    for m in re.finditer(r"(?<![a-zA-Z0-9])(--[a-zA-Z0-9][-a-zA-Z0-9]*|-[a-zA-Z0-9])\b", text):
        flag = m.group(1)
        if re.fullmatch(r"-[0-9]", flag):
            continue
        node.add_flag(flag)


def parse_args_into_tree(
    base_route: str,
    args_str: str,
    summary: str,
    nodes: dict[str, NodeSpec],
) -> None:
    node = nodes[base_route]
    node.add_flag("-h", "Show help")
    node.add_flag("--help", "Show help")
    if not args_str or not args_str.strip():
        return

    unwrapped = unwrap_outer_branch_group(args_str)
    branches = split_top_level_pipes(unwrapped)

    for branch in branches:
        if not branch:
            continue
        tokens = tokenize_branch(branch)
        if not tokens:
            continue

        first = tokens[0]
        if not first.startswith(("-", "[", "<", '"')):
            kw_alts = [w.strip() for w in first.split("|") if re.fullmatch(r"[a-z][a-z0-9_-]*", w.strip())]
            if kw_alts and len(kw_alts) == len(first.split("|")):
                rest_str = " ".join(tokens[1:])
                for kw in kw_alts:
                    node.add_subcommand(kw, f"{base_route} {kw}".strip())
                    sub_route = f"{base_route} {kw}".strip() if base_route else kw
                    sub_node = nodes[sub_route]
                    sub_node.add_flag("-h", "Show help")
                    sub_node.add_flag("--help", "Show help")
                    parse_single_command_tokens(sub_route, tokens[1:], sub_node)
                    if rest_str:
                        extract_flags_from_text(rest_str, sub_node)
                continue

        extract_flags_from_text(branch, node)
        parse_single_command_tokens(base_route, tokens, node)


def parse_single_command_tokens(route: str, tokens: list[str], node: NodeSpec) -> None:
    pos_idx = 0
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            node.add_positional(pos_idx, [], None, True, True)
            break

        is_bracketed = len(tok) >= 2 and tok[0] in "[<" and tok[-1] in "]>"
        inner = tok[1:-1].strip() if is_bracketed else tok
        if is_bracketed and re.match(r"^(--[a-zA-Z0-9]|-[a-zA-Z])", inner):
            extract_flags_from_text(inner, node)
            i += 1
            continue

        if re.match(r"^(--[a-zA-Z0-9]|-[a-zA-Z])", tok):
            extract_flags_from_text(tok, node)
            flag_name = tok.split("=", 1)[0]
            if flag_name in KNOWN_VALUE_FLAGS and "=" not in tok and i + 1 < len(tokens):
                i += 2
                continue
            i += 1
            continue

        choices, provider, allow_files, variadic = classify_placeholder(route, tok)
        node.add_positional(pos_idx, choices, provider, allow_files, variadic)
        pos_idx += 1
        i += 1


def fish_sq(text: str, keep_tab: bool = False) -> str:
    """Escape a string for single-quoted Fish literal."""
    clean = text.replace("\n", " ").replace("\r", " ")
    if not keep_tab:
        clean = clean.replace("\t", " ")
    return "'" + clean.replace("\\", "\\\\").replace("'", "\\'") + "'"


def fish_comp_item(candidate: str, desc: str = "") -> str:
    cand_clean = candidate.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    desc_clean = desc.replace("\n", " ").replace("\r", " ").replace("\t", " ")
    if desc_clean:
        return fish_sq(f"{cand_clean}\t{desc_clean}", keep_tab=True)
    return fish_sq(cand_clean)


def build_fish_script(cmds: list[dict], group_descs: dict[str, str]) -> str:
    nodes: dict[str, NodeSpec] = defaultdict(NodeSpec)
    nodes[""].add_flag("-h", "Show help")
    nodes[""].add_flag("--help", "Show help")
    nodes[""].add_flag("-v", "Show Omarchy version")
    nodes[""].add_flag("--version", "Show Omarchy version")

    direct_summaries: dict[str, str] = {}
    for cmd in cmds:
        if cmd.get("hidden"):
            continue
        summary = (cmd.get("summary") or "").strip()
        for r in cmd.get("routes") or [cmd["route"]]:
            parts = r.split()
            if not parts or parts[0] != "omarchy":
                continue
            rel = " ".join(parts[1:])
            if rel and summary:
                direct_summaries[rel] = summary

    for cmd in cmds:
        if cmd.get("hidden"):
            continue
        summary = (cmd.get("summary") or "").strip()
        args_str = (cmd.get("args") or "").strip()
        all_routes = list(cmd.get("routes") or [cmd["route"]])
        for alias in cmd.get("aliases") or []:
            if alias not in all_routes:
                all_routes.append(alias)

        for r in all_routes:
            parts = r.split()
            if not parts or parts[0] != "omarchy":
                continue
            words = parts[1:]
            for depth in range(len(words)):
                parent = " ".join(words[:depth])
                word = words[depth]
                child_path = " ".join(words[: depth + 1])
                is_leaf = depth == len(words) - 1

                if is_leaf and summary:
                    nodes[parent].add_subcommand(word, summary, overwrite=True)
                elif child_path in direct_summaries:
                    nodes[parent].add_subcommand(word, direct_summaries[child_path])
                elif depth == 0 and word in group_descs:
                    nodes[parent].add_subcommand(word, group_descs[word])
                else:
                    nodes[parent].add_subcommand(word, f"{child_path.title()} commands")

            leaf_route = " ".join(words)
            parse_args_into_tree(leaf_route, args_str, summary, nodes)

    lines: list[str] = [
        "# Auto-generated Fish completions and inline autosuggestions for `omarchy`",
        "# Generated by generate-omarchy-fish-completions.py",
        "",
        "set -g __omarchy_comp_results",
        "set -g __omarchy_flag_results",
        "set -g __omarchy_allow_files 0",
        "set -g __omarchy_static_active 0",
        "set -g __omarchy_static_ctx ''",
        "",
        "function __omarchy_complete_themes",
        "    omarchy theme list 2>/dev/null",
        "end",
        "",
        "function __omarchy_complete_fonts",
        "    omarchy font list 2>/dev/null",
        "end",
        "",
        "function __omarchy_complete_icons",
        "    omarchy icons list 2>/dev/null",
        "end",
        "",
        "function __omarchy_complete_kernels",
        "    omarchy kernel list 2>/dev/null",
        "end",
        "",
        "function __omarchy_complete_plugins",
        "    if command -q jq",
        '        omarchy plugin list --json 2>/dev/null | jq -r \'.[] | "\\(.id)\\t\\(.name)"\' 2>/dev/null',
        "    else",
        "        omarchy plugin list 2>/dev/null",
        "    end",
        "end",
        "",
        "function __omarchy_complete_languages",
        '    omarchy language list 2>/dev/null | awk -F\'\\t\' \'NF>=2 {print $2 "\\t" $1}\'',
        "end",
        "",
        "function __omarchy_complete_monitors",
        "    if command -q hyprctl; and command -q jq",
        '        hyprctl monitors -j 2>/dev/null | jq -r \'.[] | "\\(.name)\\t\\(.description)"\' 2>/dev/null',
        "    end",
        "end",
        "",
        "function __omarchy_complete_hook_types",
        "    printf '%s\\t%s\\n' \\",
        "        battery-low 'Low battery event' \\",
        "        font-set 'After font change' \\",
        "        post-boot 'After desktop startup' \\",
        "        post-update 'After omarchy update' \\",
        "        pre-refresh-pacman 'Before pacman refresh transaction' \\",
        "        theme-set 'After theme change'",
        "    for d in ~/.config/omarchy/hooks/*.d",
        "        if test -d \"$d\"",
        "            string replace -r '\\.d$' '' -- ( path basename \"$d\" )",
        "        end",
        "    end",
        "end",
        "",
        "function __omarchy_complete_refresh_configs",
        "    set -l cfg_root /usr/share/omarchy/config",
        "    if set -q OMARCHY_PATH; and test -d \"$OMARCHY_PATH/config\"",
        "        set cfg_root \"$OMARCHY_PATH/config\"",
        "    end",
        "    if test -d \"$cfg_root\"",
        "        find \"$cfg_root\" -mindepth 1 -type f -printf '%P\\n' 2>/dev/null | sort",
        "    end",
        "end",
        "",
        "function __omarchy_complete_repo_pkgs",
        "    pacman -Slq 2>/dev/null",
        "end",
        "",
        "function __omarchy_complete_installed_pkgs",
        "    pacman -Qq 2>/dev/null",
        "end",
        "",
        "function __omarchy_run_provider -a provider mode",
        "    switch \"$provider\"",
        "        case themes",
        "            set -a __omarchy_comp_results (__omarchy_complete_themes)",
        "        case themes_or_dirs",
        "            set -a __omarchy_comp_results (__omarchy_complete_themes)",
        "            set -g __omarchy_allow_files 1",
        "        case fonts",
        "            set -a __omarchy_comp_results (__omarchy_complete_fonts)",
        "        case icons",
        "            set -a __omarchy_comp_results (__omarchy_complete_icons)",
        "        case kernels",
        "            set -a __omarchy_comp_results (__omarchy_complete_kernels)",
        "        case plugins",
        "            set -a __omarchy_comp_results (__omarchy_complete_plugins)",
        "        case languages",
        "            set -a __omarchy_comp_results (__omarchy_complete_languages)",
        "        case monitors",
        "            set -a __omarchy_comp_results (__omarchy_complete_monitors)",
        "        case hook_types",
        "            set -a __omarchy_comp_results (__omarchy_complete_hook_types)",
        "        case refresh_configs",
        "            set -a __omarchy_comp_results (__omarchy_complete_refresh_configs)",
        "        case repo_pkgs",
        "            if test \"$mode\" != autosuggest",
        "                set -a __omarchy_comp_results (__omarchy_complete_repo_pkgs)",
        "            end",
        "        case installed_pkgs",
        "            set -a __omarchy_comp_results (__omarchy_complete_installed_pkgs)",
        "        case agents",
        "            set -a __omarchy_comp_results " + " ".join(fish_sq(a) for a in AGENT_HARNESS_CHOICES),
        "        case dirs files",
        "            set -g __omarchy_allow_files 1",
        "    end",
        "end",
        "",
        "function __omarchy_flag_takes_value -a flag first_word",
        "    if test \"$flag\" = -i",
        "        test \"$first_word\" = notification -o \"$first_word\" = osd",
        "        return $status",
        "    end",
        "    switch \"$flag\"",
        "        case " + " ".join(fish_sq(k) for k in sorted(KNOWN_VALUE_FLAGS) if k != "-i"),
        "            return 0",
        "        case '*'",
        "            return 1",
        "    end",
        "end",
        "",
        "function __omarchy_complete_flag_value -a flag mode",
        "    switch \"$flag\"",
    ]

    for flag, spec in sorted(KNOWN_VALUE_FLAGS.items()):
        if spec == "none":
            continue
        lines.append(f"        case {fish_sq(flag)}")
        if spec.startswith("choices:"):
            vals = spec.split(":", 1)[1].split("|")
            lines.append("            set -a __omarchy_comp_results " + " ".join(fish_sq(v) for v in vals))
        else:
            lines.append(f"            __omarchy_run_provider {fish_sq(spec)} \"$mode\"")

    lines += [
        "    end",
        "end",
        "",
        "function __omarchy_is_known_node -a route",
        "    switch \"$route\"",
    ]

    non_empty_nodes = sorted(k for k in nodes if k)
    for idx in range(0, len(non_empty_nodes), 12):
        chunk = non_empty_nodes[idx : idx + 12]
        lines.append("        case " + " ".join(fish_sq(k) for k in chunk))
        lines.append("            return 0")

    lines += [
        "        case '*'",
        "            return 1",
        "    end",
        "end",
        "",
        "function __omarchy_emit_subcommands -a route",
        "    switch \"$route\"",
    ]

    for route in sorted(nodes):
        subs = nodes[route].subcommands
        if not subs:
            continue
        lines.append(f"        case {fish_sq(route)}")
        items = [fish_comp_item(w, desc) for w, desc in sorted(subs.items())]
        lines.append("            set -a __omarchy_comp_results " + " ".join(items))

    lines += [
        "    end",
        "end",
        "",
        "function __omarchy_emit_flags -a route",
        "    switch \"$route\"",
    ]

    for route in sorted(nodes):
        fl = nodes[route].flags
        if not fl:
            continue
        lines.append(f"        case {fish_sq(route)}")
        items = [fish_comp_item(f, desc) for f, desc in sorted(fl.items())]
        lines.append("            set -a __omarchy_flag_results " + " ".join(items))

    lines += [
        "    end",
        "end",
        "",
        "function __omarchy_emit_positional -a route idx mode",
        "    switch \"$route\"",
    ]

    for route in sorted(nodes):
        spec = nodes[route]
        if not spec.positional:
            continue
        lines.append(f"        case {fish_sq(route)}")
        if spec.variadic_from is not None:
            lines.append(f"            if test $idx -ge {spec.variadic_from}")
            lines.append(f"                set idx {spec.variadic_from}")
            lines.append("            end")
        lines.append("            switch $idx")
        for pos_idx in sorted(spec.positional):
            choices, providers, allow_files = spec.positional[pos_idx]
            if not choices and not providers and not allow_files:
                continue
            lines.append(f"                case {pos_idx}")
            if choices:
                lines.append(
                    "                    set -a __omarchy_comp_results "
                    + " ".join(fish_sq(c) for c in choices)
                )
            for prov in sorted(providers):
                lines.append(f"                    __omarchy_run_provider {fish_sq(prov)} \"$mode\"")
            if allow_files:
                lines.append("                    set -g __omarchy_allow_files 1")
        lines.append("            end")

    lines += [
        "    end",
        "end",
        "",
        "function __omarchy_resolve_context -a mode",
        "    set -g __omarchy_comp_results",
        "    set -g __omarchy_flag_results",
        "    set -g __omarchy_allow_files 0",
        "",
        "    set -l tokens (commandline -opc)",
        "    set -l cur (commandline -ct)",
        "    set -e tokens[1]",
        "",
        "    set -l words",
        "    set -l prev_flag ''",
        "    set -l skip_next 0",
        "    set -l seen_double_dash 0",
        "",
        "    for tok in $tokens",
        "        if test $seen_double_dash -eq 1",
        "            set -a words \"$tok\"",
        "            set prev_flag ''",
        "            continue",
        "        end",
        "        if test \"$tok\" = '--'",
        "            set seen_double_dash 1",
        "            set prev_flag ''",
        "            continue",
        "        end",
        "        if test $skip_next -eq 1",
        "            set skip_next 0",
        "            set prev_flag ''",
        "            continue",
        "        end",
        "        if string match -q -- '-*' \"$tok\"",
        "            if string match -q -- '*=*' \"$tok\"",
        "                set prev_flag ''",
        "            else if __omarchy_flag_takes_value \"$tok\" \"$words[1]\"",
        "                set skip_next 1",
        "                set prev_flag \"$tok\"",
        "            else",
        "                set prev_flag ''",
        "            end",
        "        else",
        "            set -a words \"$tok\"",
        "            set prev_flag ''",
        "        end",
        "    end",
        "",
        "    if test -n \"$prev_flag\"",
        "        __omarchy_complete_flag_value \"$prev_flag\" \"$mode\"",
        "        return 0",
        "    end",
        "",
        "    set -l matched_route ''",
        "    set -l arg_idx 0",
        "    set -l nwords (count $words)",
        "    if test $nwords -gt 0",
        "        for len in (seq $nwords -1 1)",
        "            set -l candidate (string join ' ' $words[1..$len])",
        "            if __omarchy_is_known_node \"$candidate\"",
        "                set matched_route \"$candidate\"",
        "                set arg_idx (math $nwords - $len)",
        "                break",
        "            end",
        "        end",
        "        if test -z \"$matched_route\"",
        "            return 0",
        "        end",
        "    end",
        "",
        "    if string match -qr -- '^(--[a-zA-Z0-9_-]+)=' \"$cur\"",
        "        set -l eq_parts (string split -m 1 '=' -- \"$cur\")",
        "        set -l f_name \"$eq_parts[1]\"",
        "        __omarchy_complete_flag_value \"$f_name\" \"$mode\"",
        "        if test (count $__omarchy_comp_results) -gt 0",
        "            set -l prefixed",
        "            for item in $__omarchy_comp_results",
        "                set -a prefixed \"$f_name=$item\"",
        "            end",
        "            set -g __omarchy_comp_results $prefixed",
        "        end",
        "        return 0",
        "    end",
        "",
        "    __omarchy_emit_flags \"$matched_route\"",
        "    if test $arg_idx -eq 0",
        "        __omarchy_emit_subcommands \"$matched_route\"",
        "    end",
        "    __omarchy_emit_positional \"$matched_route\" $arg_idx \"$mode\"",
        "    return 0",
        "end",
        "",
        "function __omarchy_clear_static",
        "    set -g __omarchy_static_active 0",
        "    set -g __omarchy_static_ctx ''",
        "    complete -c omarchy -e",
        "    complete -c omarchy -n 'test \"$__omarchy_allow_files\" = 1' -F",
        "    complete -c omarchy -n '__omarchy_prepare_completions' -f -a '$__omarchy_comp_results'",
        "end",
        "",
        "function __omarchy_prepare_completions",
        "    if test \"$__omarchy_static_active\" = 1",
        "        __omarchy_clear_static",
        "    end",
        "    __omarchy_resolve_context tab",
        "    set -l cur (commandline -ct)",
        "    if string match -q -- '-*' \"$cur\"; and not string match -q -- '--*=*' \"$cur\"",
        "        set -g __omarchy_comp_results $__omarchy_flag_results",
        "        return 0",
        "    end",
        "    if test (count $__omarchy_comp_results) -eq 0 -a $__omarchy_allow_files -eq 1",
        "        return 1",
        "    end",
        "    return 0",
        "end",
        "",
        "function __omarchy_sync_autosuggest",
        "    set -l tokens (commandline -opc)",
        "    if test (count $tokens) -eq 0; or test \"$tokens[1]\" != omarchy",
        "        if test \"$__omarchy_static_active\" = 1",
        "            __omarchy_clear_static",
        "        end",
        "        return",
        "    end",
        "    set -l cur (commandline -ct)",
        "    set -l eq_prefix ''",
        "    if string match -qr -- '^(--[a-zA-Z0-9_-]+)=' \"$cur\"",
        "        set eq_prefix (string replace -r '^(--[a-zA-Z0-9_-]+=).*$' '$1' -- \"$cur\")",
        "    end",
        "    set -l ctx_key (string join \\x1f -- $tokens)\"\\x1e$eq_prefix\"",
        "    if test \"$__omarchy_static_active\" = 1 -a \"$ctx_key\" = \"$__omarchy_static_ctx\"",
        "        return",
        "    end",
        "",
        "    __omarchy_clear_static",
        "    __omarchy_resolve_context autosuggest",
        "    set -g __omarchy_static_active 1",
        "    set -g __omarchy_static_ctx \"$ctx_key\"",
        "",
        "    if test (count $__omarchy_comp_results) -gt 0",
        "        set -l formatted",
        "        for item in $__omarchy_comp_results",
        "            set -l parts (string split -m 1 \\t -- \"$item\")",
        "            set -l c (string escape -- \"$parts[1]\")",
        "            if set -q parts[2]; and test -n \"$parts[2]\"",
        "                set -l d (string escape -- \"$parts[2]\")",
        "                set -a formatted \"$c\\\\t$d\"",
        "            else",
        "                set -a formatted \"$c\"",
        "            end",
        "        end",
        "        set -l arg_str (string join ' ' -- $formatted)",
        "        if test $__omarchy_allow_files -eq 1",
        "            complete -c omarchy -F -a \"$arg_str\"",
        "        else",
        "            complete -c omarchy -f -a \"$arg_str\"",
        "        end",
        "    else if test $__omarchy_allow_files -eq 1",
        "        complete -c omarchy -F",
        "    else",
        "        complete -c omarchy -f",
        "    end",
        "",
        "    for fitem in $__omarchy_flag_results",
        "        set -l fparts (string split -m 1 \\t -- \"$fitem\")",
        "        set -l fname \"$fparts[1]\"",
        "        set -l fdesc ''",
        "        if set -q fparts[2]",
        "            set fdesc \"$fparts[2]\"",
        "        end",
        "        if string match -q -- '--*' \"$fname\"",
        "            set -l lname (string sub -s 3 -- \"$fname\")",
        "            if test -n \"$lname\"",
        "                if test -n \"$fdesc\"",
        "                    complete -c omarchy -f -l \"$lname\" -d \"$fdesc\"",
        "                else",
        "                    complete -c omarchy -f -l \"$lname\"",
        "                end",
        "            end",
        "        else if string match -qr -- '^-[a-zA-Z0-9]$' \"$fname\"",
        "            set -l sname (string sub -s 2 -- \"$fname\")",
        "            if test -n \"$fdesc\"",
        "                complete -c omarchy -f -s \"$sname\" -d \"$fdesc\"",
        "            else",
        "                complete -c omarchy -f -s \"$sname\"",
        "            end",
        "        end",
        "    end",
        "end",
        "",
        "__omarchy_clear_static",
        "",
    ]

    return "\n".join(lines)


def build_autosuggest_conf_script() -> str:
    lines = [
        "# Auto-generated interactive inline autosuggestion sync for `omarchy`",
        "# Enables live gray command-tree predictions (`omarchy th[eme]`, `omarchy theme se[t]`, etc.)",
        "# by syncing Fish's static completion table to the active `omarchy` command prefix.",
        "# Set `set -g omarchy_fish_autosuggest 0` to disable keybinding sync.",
        "",
        "if status is-interactive",
        "    function __omarchy_ensure_completions_loaded",
        "        if not functions -q __omarchy_sync_autosuggest",
        "            for dir in $fish_complete_path",
        "                if test -f \"$dir/omarchy.fish\"",
        "                    source \"$dir/omarchy.fish\"",
        "                    break",
        "                end",
        "            end",
        "        end",
        "    end",
        "",
        "    function __omarchy_autosuggest_pre_insert",
        "        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1",
        "            return",
        "        end",
        "        set -l proc (commandline -cp)",
        "        if not string match -qr '^\\s*omarchy\\s' -- \"$proc\"",
        "            if test \"$__omarchy_static_active\" = 1; and functions -q __omarchy_clear_static",
        "                __omarchy_clear_static",
        "            end",
        "            return",
        "        end",
        "        __omarchy_ensure_completions_loaded",
        "        if functions -q __omarchy_sync_autosuggest",
        "            __omarchy_sync_autosuggest",
        "        end",
        "    end",
        "",
        "    function __omarchy_autosuggest_pre_clear",
        "        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1",
        "            return",
        "        end",
        "        if test \"$__omarchy_static_active\" = 1; and functions -q __omarchy_clear_static",
        "            __omarchy_clear_static",
        "        end",
        "    end",
        "",
        "    function __omarchy_autosuggest_post_edit",
        "        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1",
        "            return",
        "        end",
        "        set -l proc (commandline -cp)",
        "        if not string match -qr '^\\s*omarchy\\s' -- \"$proc\"",
        "            if test \"$__omarchy_static_active\" = 1; and functions -q __omarchy_clear_static",
        "                __omarchy_clear_static",
        "            end",
        "            return",
        "        end",
        "        set -l cur (commandline -ct)",
        "        if test -z \"$cur\"",
        "            if test \"$__omarchy_static_active\" = 1; and functions -q __omarchy_clear_static",
        "                __omarchy_clear_static",
        "            end",
        "            return",
        "        end",
        "        __omarchy_ensure_completions_loaded",
        "        if functions -q __omarchy_sync_autosuggest",
        "            __omarchy_sync_autosuggest",
        "        end",
        "    end",
        "",
        "    function __omarchy_wrap_bind -a mode placement pre_hook post_hook key",
        "        set -l lines",
        "        set -l scope_args",
        "        if test -z \"$key\"",
        "            set lines (bind -M \"$mode\" --user '' 2>/dev/null)",
        "            if test (count $lines) -eq 0",
        "                set lines (bind -M \"$mode\" --preset '' 2>/dev/null)",
        "                set scope_args --preset",
        "            end",
        "        else",
        "            set lines (bind -M \"$mode\" --user \"$key\" 2>/dev/null)",
        "            if test (count $lines) -eq 0",
        "                set lines (bind -M \"$mode\" --preset \"$key\" 2>/dev/null)",
        "                set scope_args --preset",
        "            end",
        "        end",
        "        if test (count $lines) -eq 0",
        "            return",
        "        end",
        "        set -l raw_line \"$lines[1]\"",
        "",
        "        set -l toks",
        "        printf '%s\\n' \"$raw_line\" | read -at toks",
        "        if test (count $toks) -lt 3; or test \"$toks[1]\" != bind",
        "            return",
        "        end",
        "",
        "        set -l idx 2",
        "        set -l ntoks (count $toks)",
        "        set -l bind_flags",
        "        while test $idx -le $ntoks",
        "            set -l t \"$toks[$idx]\"",
        "            if test \"$t\" = --preset -o \"$t\" = --user",
        "                set idx (math $idx + 1)",
        "            else if test \"$t\" = -s -o \"$t\" = --silent",
        "                set -a bind_flags \"$t\"",
        "                set idx (math $idx + 1)",
        "            else if test \"$t\" = -M -o \"$t\" = --mode",
        "                set idx (math $idx + 2)",
        "            else if test \"$t\" = -m -o \"$t\" = --sets-mode",
        "                set -l next_idx (math $idx + 1)",
        "                set -a bind_flags \"$t\" \"$toks[$next_idx]\"",
        "                set idx (math $idx + 2)",
        "            else",
        "                break",
        "            end",
        "        end",
        "        set idx (math $idx + 1)",
        "        if test $idx -gt $ntoks",
        "            return",
        "        end",
        "",
        "        set -l actions",
        "        set -l had_hook 0",
        "        for a in $toks[$idx..$ntoks]",
        "            if contains -- \"$a\" __omarchy_autosuggest_pre_insert __omarchy_autosuggest_pre_clear __omarchy_autosuggest_post_edit",
        "                set had_hook 1",
        "            else",
        "                set -a actions \"$a\"",
        "            end",
        "        end",
        "        if test (count $actions) -eq 0",
        "            return",
        "        end",
        "",
        "        if test \"$placement\" = unwrap",
        "            if test $had_hook -eq 1",
        "                bind $scope_args -M \"$mode\" $bind_flags \"$key\" $actions",
        "            end",
        "            return",
        "        end",
        "",
        "        if test \"$placement\" = pre",
        "            bind $scope_args -M \"$mode\" $bind_flags \"$key\" \"$pre_hook\" $actions",
        "        else if test \"$placement\" = around",
        "            bind $scope_args -M \"$mode\" $bind_flags \"$key\" \"$pre_hook\" $actions \"$post_hook\"",
        "        else",
        "            bind $scope_args -M \"$mode\" $bind_flags \"$key\" $actions \"$post_hook\"",
        "        end",
        "    end",
        "",
        "    function __omarchy_uninstall_autosuggest_bindings",
        "        for mode in default insert",
        "            __omarchy_wrap_bind \"$mode\" unwrap '' '' ''",
        "            for k in space backspace shift-backspace ctrl-h delete \\",
        "                right ctrl-f end ctrl-e alt-right alt-f ctrl-right shift-right \\",
        "                ctrl-n ctrl-w alt-backspace ctrl-backspace ctrl-u ctrl-k ctrl-c enter",
        "                __omarchy_wrap_bind \"$mode\" unwrap '' '' \"$k\"",
        "            end",
        "        end",
        "        if test \"$__omarchy_static_active\" = 1; and functions -q __omarchy_clear_static",
        "            __omarchy_clear_static",
        "        end",
        "    end",
        "",
        "    function __omarchy_install_autosuggest_bindings",
        "        if set -q omarchy_fish_autosuggest; and test \"$omarchy_fish_autosuggest\" = 0",
        "            return",
        "        end",
        "        if not command -q omarchy",
        "            return",
        "        end",
        "        set -l mode default",
        "        if string match -q '*vi*' -- \"$fish_key_bindings\"",
        "            set mode insert",
        "        end",
        "        set -g __omarchy_needs_rebind 0",
        "        __omarchy_wrap_bind \"$mode\" pre __omarchy_autosuggest_pre_insert '' ''",
        "        for k in space backspace shift-backspace ctrl-h delete \\",
        "            right ctrl-f end ctrl-e alt-right alt-f ctrl-right shift-right \\",
        "            ctrl-n ctrl-w alt-backspace ctrl-backspace ctrl-u ctrl-k ctrl-c enter",
        "            __omarchy_wrap_bind \"$mode\" around __omarchy_autosuggest_pre_clear __omarchy_autosuggest_post_edit \"$k\"",
        "        end",
        "    end",
        "",
        "    function __omarchy_on_autosuggest_toggle --on-variable omarchy_fish_autosuggest",
        "        if not set -q __omarchy_autosuggest_ready",
        "            return",
        "        end",
        "        if set -q omarchy_fish_autosuggest; and test \"$omarchy_fish_autosuggest\" = 0",
        "            set -g __omarchy_needs_rebind 0",
        "            __omarchy_uninstall_autosuggest_bindings",
        "        else",
        "            set -g __omarchy_needs_rebind 1",
        "            __omarchy_install_autosuggest_bindings",
        "        end",
        "    end",
        "",
        "    function __omarchy_on_key_bindings_change --on-variable fish_key_bindings --on-variable __fish_active_key_bindings",
        "        if set -q __omarchy_autosuggest_ready",
        "            set -g __omarchy_needs_rebind 1",
        "        end",
        "    end",
        "",
        "    function __omarchy_autosuggest_on_prompt --on-event fish_prompt",
        "        if not set -q __omarchy_autosuggest_ready",
        "            set -g __omarchy_autosuggest_ready 1",
        "            set -g __omarchy_needs_rebind 1",
        "        end",
        "        if test \"$__omarchy_needs_rebind\" = 1",
        "            __omarchy_install_autosuggest_bindings",
        "        end",
        "    end",
        "end",
        "",
    ]
    return "\n".join(lines)


def atomic_write(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + f".tmp.{os.getpid()}")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Output Fish completion file (default: {DEFAULT_OUT})",
    )
    parser.add_argument(
        "--autosuggest-out",
        type=Path,
        default=DEFAULT_AUTOSUGGEST_OUT,
        help=f"Output Fish conf.d autosuggest helper (default: {DEFAULT_AUTOSUGGEST_OUT})",
    )
    parser.add_argument(
        "--no-autosuggest",
        action="store_true",
        help="Only generate completions/omarchy.fish without conf.d/omarchy-autosuggest.fish",
    )
    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Suppress informational output",
    )
    args = parser.parse_args()

    omarchy_bin = shutil.which("omarchy")
    if not omarchy_bin:
        if not args.quiet:
            print("omarchy binary not found on PATH; skipping Fish completion generation.", file=sys.stderr)
        return 0

    router_path = Path(omarchy_bin).resolve()
    if not router_path.is_file():
        router_path = OMARCHY_ROUTER

    group_descs = load_group_descriptions(router_path)
    cmds = load_omarchy_commands(omarchy_bin)

    out_path: Path = args.out.expanduser()
    script = build_fish_script(cmds, group_descs)
    atomic_write(out_path, script)

    if not args.no_autosuggest:
        autosug_path: Path = args.autosuggest_out.expanduser()
        autosug_script = build_autosuggest_conf_script()
        atomic_write(autosug_path, autosug_script)
        if not args.quiet:
            print(
                f"Generated {out_path} ({len(cmds)} commands, {len(script.splitlines())} lines) "
                f"and {autosug_path} ({len(autosug_script.splitlines())} lines)"
            )
    elif not args.quiet:
        print(f"Generated {out_path} ({len(cmds)} commands, {len(script.splitlines())} lines)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
