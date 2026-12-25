# Interactive inline autosuggestion sync for `omarchy`.
# Enables live gray command-tree predictions (`omarchy th[eme]`, `omarchy theme se[t]`, etc.)
# by syncing Fish's static completion table to the active `omarchy` command prefix.
# Set `set -g omarchy_fish_autosuggest 0` to disable keybinding sync.

if status is-interactive
    function __omarchy_ensure_completions_loaded
        if not functions -q __omarchy_sync_autosuggest
            for dir in $fish_complete_path
                if test -f "$dir/omarchy.fish"
                    source "$dir/omarchy.fish"
                    break
                end
            end
        end
    end

    function __omarchy_autosuggest_pre_insert
        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1
            return
        end
        set -l proc (commandline -cp)
        if not string match -qr '^\s*omarchy\s' -- "$proc"
            if test "$__omarchy_static_active" = 1; and functions -q __omarchy_clear_static
                __omarchy_clear_static
            end
            return
        end
        __omarchy_ensure_completions_loaded
        if functions -q __omarchy_sync_autosuggest
            __omarchy_sync_autosuggest
        end
    end

    function __omarchy_autosuggest_pre_clear
        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1
            return
        end
        if test "$__omarchy_static_active" = 1; and functions -q __omarchy_clear_static
            __omarchy_clear_static
        end
    end

    function __omarchy_autosuggest_post_edit
        if commandline --paging-mode; or commandline --search-mode; or commandline --search-field >/dev/null 2>&1
            return
        end
        set -l proc (commandline -cp)
        if not string match -qr '^\s*omarchy\s' -- "$proc"
            if test "$__omarchy_static_active" = 1; and functions -q __omarchy_clear_static
                __omarchy_clear_static
            end
            return
        end
        set -l cur (commandline -ct)
        if test -z "$cur"
            if test "$__omarchy_static_active" = 1; and functions -q __omarchy_clear_static
                __omarchy_clear_static
            end
            return
        end
        __omarchy_ensure_completions_loaded
        if functions -q __omarchy_sync_autosuggest
            __omarchy_sync_autosuggest
        end
    end

    function __omarchy_wrap_bind -a mode placement pre_hook post_hook key
        set -l lines
        if test -z "$key"
            set lines (bind -M "$mode" --user '' 2>/dev/null)
            if test (count $lines) -eq 0
                set lines (bind -M "$mode" --preset '' 2>/dev/null)
            end
        else
            set lines (bind -M "$mode" --user "$key" 2>/dev/null)
            if test (count $lines) -eq 0
                set lines (bind -M "$mode" --preset "$key" 2>/dev/null)
            end
        end
        if test (count $lines) -eq 0
            return
        end
        set -l raw_line "$lines[1]"

        set -l toks
        printf '%s\n' "$raw_line" | read -at toks
        if test (count $toks) -lt 3; or test "$toks[1]" != bind
            return
        end

        set -l idx 2
        set -l ntoks (count $toks)
        set -l bind_flags
        while test $idx -le $ntoks
            set -l t "$toks[$idx]"
            if test "$t" = --preset -o "$t" = --user
                set idx (math $idx + 1)
            else if test "$t" = -s -o "$t" = --silent
                set -a bind_flags "$t"
                set idx (math $idx + 1)
            else if test "$t" = -M -o "$t" = --mode
                set idx (math $idx + 2)
            else if test "$t" = -m -o "$t" = --sets-mode
                set -l next_idx (math $idx + 1)
                set -a bind_flags "$t" "$toks[$next_idx]"
                set idx (math $idx + 2)
            else
                break
            end
        end
        set idx (math $idx + 1)
        if test $idx -gt $ntoks
            return
        end

        set -l actions
        for a in $toks[$idx..$ntoks]
            if not contains -- "$a" __omarchy_autosuggest_pre_insert __omarchy_autosuggest_pre_clear __omarchy_autosuggest_post_edit
                set -a actions "$a"
            end
        end
        if test (count $actions) -eq 0
            return
        end

        if test "$placement" = pre
            bind -M "$mode" $bind_flags "$key" "$pre_hook" $actions
        else if test "$placement" = around
            bind -M "$mode" $bind_flags "$key" "$pre_hook" $actions "$post_hook"
        else
            bind -M "$mode" $bind_flags "$key" $actions "$post_hook"
        end
    end

    function __omarchy_install_autosuggest_bindings
        if set -q omarchy_fish_autosuggest; and test "$omarchy_fish_autosuggest" = 0
            return
        end
        if not command -q omarchy
            return
        end
        set -l mode default
        if string match -q '*vi*' -- "$fish_key_bindings"
            set mode insert
        end
        __omarchy_wrap_bind "$mode" pre __omarchy_autosuggest_pre_insert '' ''
        for k in space backspace shift-backspace ctrl-h delete \
            right ctrl-f end ctrl-e alt-right alt-f ctrl-right shift-right \
            ctrl-n ctrl-w alt-backspace ctrl-backspace ctrl-u ctrl-k ctrl-c enter
            __omarchy_wrap_bind "$mode" around __omarchy_autosuggest_pre_clear __omarchy_autosuggest_post_edit "$k"
        end
    end

    function __omarchy_on_key_bindings_change --on-variable fish_key_bindings
        if set -q __omarchy_autosuggest_ready
            __omarchy_install_autosuggest_bindings
        end
    end

    function __omarchy_autosuggest_first_prompt --on-event fish_prompt
        functions -e __omarchy_autosuggest_first_prompt
        set -g __omarchy_autosuggest_ready 1
        __omarchy_install_autosuggest_bindings
    end
end
