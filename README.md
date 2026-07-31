# Kanata App-Polymorphic Config Framework

A framework for building an **app-polymorphic kanata keyboard configuration** — the same key combo dispatches different actions depending on which application has focus.

## How It Works

The config defines a rich set of layers and key combos. For combos that should behave differently per-app (e.g. "new tab", "navigate panes", "search"), the action is implemented as a `switch` statement that checks which virtual key is currently pressed. External software (e.g. [KWanata](https://github.com/jfsicilia/kwanata)) watches for app focus changes and tells kanata which app is active by pressing a virtual key (`vk_<app>`).

Each app gets a subdirectory under `actions/` containing per-interface action files. The sync scripts generate and maintain the switch conditions automatically.

## Repository Structure

```
scripts/      sync tools (installed to ~/.local/bin)
service/      systemd user service file
```

The kanata configuration itself is **not** part of this repo — keep it in its
own repo and link it into place. These tools only read and rewrite whatever
lives at `~/.config/kanata`.

## Installation

1. **Link your kanata config** (do this first — nothing here deploys a config):

   ```bash
   ln -s /path/to/your-kanata-config ~/.config/kanata
   ```

2. **Run the installer** — copies the sync scripts to `~/.local/bin` and the
   systemd user service into place:

   ```bash
   ./install.sh
   ```

3. **Enable the service:**

   ```bash
   systemctl --user enable --now kanata.service
   ```

4. **Verify it's running:**

   ```bash
   systemctl --user status kanata.service
   journalctl --user -u kanata -f -n 50
   ```

> The service listens on port 10101 for kanata IPC messages.

## Adding a New App

1. **Create the app directory** with at least a defs file:

   ```bash
   mkdir -p ~/.config/kanata/actions/myapp
   printf '(defvar\n)\n' > ~/.config/kanata/actions/myapp/myapp_defs.kbd
   ```

2. **Generate the per-interface files** — this registers `vk_myapp` and fills
   each `myapp_<iface>.kbd` with commented placeholders for every action:

   ```bash
   kanata_sync_apps.py -f
   kanata_sync_all_apps_interfaces.sh -f
   ```

3. **Implement actions** — open each `myapp_*.kbd` file. Commented-out lines are placeholders; uncomment and fill in the action:

   ```lisp
   ;; Before (placeholder):
   ;; myapp_action_tabs_next   C-tab

   ;; After (implemented):
   myapp_action_tabs_next   C-tab
   ```

4. **Register the app** — run the sync script to add `vk_myapp` to `kanata.kbd` and wire all implemented actions into switch conditions:

   ```bash
   kanata_sync_apps.py -f
   ```

5. **Reload kanata:** `RCtrl + k` (or `systemctl --user restart kanata.service`)

## Interface Priority

When multiple apps are active simultaneously (e.g. nvim inside tmux), switch conditions are checked in priority order. Control per-interface priority by adding a numeric index to the filename:

```
myapp_groups.1.kbd   # priority 1 — checked first
myapp_groups.kbd     # priority 0 (default)
```

Lower numbers are checked first. Reversed-priority actions use the `~action_<name>` prefix in the interface file.

## Adding a New Action to an Interface

1. Edit the relevant `~/.config/kanata/actions/actions_<name>.iface.kbd`
2. Add the new action with the `;;@iface@` tag:
   ```lisp
   action_my_new_action (t! unmod_all (switch ;;@iface@
     () XX break
   ))
   ```
3. Run `kanata_sync_all_apps_interfaces.sh` to propagate the placeholder to all per-app files.
4. Implement it in each app file that needs it, then run `kanata_sync_apps.py -f`.

## Backtick Shorthand

Per-app action files support a backtick shorthand that `kanata_sync_interfaces.py` converts to kanata macro syntax:

```lisp
;; Shorthand:
myapp_action_save   `:w{ent}`

;; Becomes:
myapp_action_save   (macro S-; w ent)
```

See `scripts/kanata_sync_interfaces.py` for the full conversion rules.

## Sync Scripts Reference

| Script | Purpose |
|--------|---------|
| `kanata_sync.sh [-f]` | Orchestrator: runs `kanata_sync_apps.py -f` then `kanata_sync_all_apps_interfaces.sh` |
| `kanata_sync_apps.py [-f]` | Regenerates the `vk_*` definitions and `include` lines at the bottom of `kanata.kbd` |
| `kanata_sync_all_apps_interfaces.sh [-f]` | Runs `kanata_sync_interfaces.py -w` on every per-app action file (incremental by default) |
| `kanata_sync_interfaces.py [-w] <file>` | Syncs one per-app file with its `actions_*.iface.kbd` definition; dry-run without `-w` |

## Key Combos Reference

- **`opts` layer** (RCtrl hold): system/kanata actions — `opts + k` reloads config
- **`omni` layer** (Caps hold): universal app actions (new, close, copy, paste, …)
- **`tabs` layer**: tab/buffer navigation
- **`panes` layer**: pane/split navigation
- **`groups` layer**: group/buffer-list navigation
- **`apps` layer** (RAlt): app launcher
- **`bookmarks` layer** (PrtSc): bookmark shortcuts
- **Homerow mods**: `a/s/d/f` = `lmet/lalt/lsft/lctl` when held; `j/k/l/;` = mirror
- **Physical key remapping**: `LCtrl→LMeta`, `LMeta→LAlt`, `LAlt→LCtrl` (Mac-like layout)
