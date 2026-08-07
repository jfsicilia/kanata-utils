#!/usr/bin/env python3
"""
Synchronize kanata configuration files based on detected per-app action files.

This script scans per-app subdirectories under actions/ (e.g. actions/app/,
actions/chrome/) for app-specific action files
(<app>_<name>[.<priority>].kbd) and performs two operations:

  1. Regenerates the bottom of kanata.kbd (below the @iface@ marker):
     - Defines a virtual key (vk_<app>) for each detected app.
     - Adds include statements for each per-app action file.

  2. Regenerates the per-app switch conditions inside each actions_*.iface.kbd:
     - For each @iface@-tagged action, inserts a pair of nested switches:
       one branch (taken when vk_apps_sort_desc is active) lists apps in
       normal priority order, the other (default case) lists them reversed.
       This lets the running config flip app priority at runtime instead of
       baking a fixed order into the file.
  3. It add actions in actions_*.iface.kbd that are missing in the per-app
     actions files.

App priority per interface is controlled by the optional numeric index in
the filename (e.g. app_groups.1.kbd = highest priority for groups
interface). Lower numbers come first in switch conditions; files without
an index are checked last, after every app that does set a priority.

Usage:
  # Interactive (asks for confirmation before writing):
  ./kanata_sync_apps.py

  # Skip confirmation:
  ./kanata_sync_apps.py -f

  # Use custom paths:
  ./kanata_sync_apps.py -f --actions-folder /path/to/actions
"""

import argparse
import re
import sys
from pathlib import Path

KANATA_EXT = "kbd"

# Sort key used for per-app files with no explicit priority index. Must sort
# after every explicit priority, so an app that sets a priority always wins
# over one that doesn't, regardless of the explicit value chosen.
NO_PRIORITY = sys.maxsize

DEFAULT_KANATA_FOLDER = Path.home() / ".config" / "kanata"
DEFAULT_KANATA_FILE = DEFAULT_KANATA_FOLDER / "kanata.kbd"
DEFAULT_ACTIONS_FOLDER = DEFAULT_KANATA_FOLDER / "actions"

GLOBAL_PREFIX = "actions_"
IFACE_PREFIX = "actions_"
IFACE_SUFFIX = ".iface"
ACTION_PREFIX = "action_"

# Matches an @iface@-tagged action definition in an interface file, e.g.:
#   action_lctl+a (t! unmod_all (switch ;;@iface@
IFACE_ACTION_RE = re.compile(r"^\s*(action_[^\s]+)\s.*@iface@.*")

# Virtual key checked at runtime to pick app priority order: normal priority
# order when active, reversed when not. Generated switch conditions branch
# on it instead of baking a fixed order into the file (see sync_interface_actions).
SORT_DESC_VK = "vk_apps_sort_desc"

# Matches the genuine default/fallback case of an @iface@ switch, e.g.:
#   () C-tab break
#   ()  $clipboard_history break  ;; Clipboard history
# Excludes the generated "() (switch ..." wrapper that opens the reversed-
# order branch, which also starts with "()" but isn't a real fallback case.
DEFAULT_CASE_RE = re.compile(
    r"^\s*\(\)\s+(?!\(switch\b)(?P<body>.*?)\s*break\s*(?P<comment>;;.*)?$"
)

# Matches an app-prefixed action in an app file, e.g.:
#   app_action_tab_next  (macro esc ...)
# group(1) = app name, group(2) = action short name (e.g. "tab_next")
APP_ACTION_RE = re.compile(r"^\s*(\w+)_action_(.+?)\s")

# Matches the @iface@ section marker in kanata.kbd.
IFACE_SECTION_RE = re.compile(r";;\s+@iface@")

# Matches the interface name and optional priority from a per-app filename
# after stripping the <app>_ prefix, e.g.:
#   "omni.kbd"           -> iface="omni", priority=None
#   "groups.1.kbd"       -> iface="groups", priority="1"
#   "!lctl|select.kbd"   -> iface="!lctl|select", priority=None
# "!" and "|" are part of interface names: an interface reachable only while
# a physical modifier is held shares that modifier's file, named
# "<!mod>|<domain>" (see the layers/ and actions/ naming conventions).
IFACE_PRIORITY_RE = re.compile(r"^([\w!|]+)(?:\.(\d+))?\.kbd$")


def _write_if_changed(path: Path, content: str) -> None:
    """Write content to a file only if it differs from the current content."""
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.write_text(content, encoding="utf-8")


def find_apps(
    actions_folder: Path,
) -> tuple[list[str], dict[str, list[tuple[str, str, int]]]]:
    """Discover per-app action files from per-app subdirectories.

    Scans subdirectories of actions_folder for files matching the pattern
    <app>_<name>[.<priority>].kbd.

    Args:
        actions_folder: Path to the actions folder containing per-app subdirs.

    Returns:
        Tuple of:
          - app_list: List of (app_name, global_priority) tuples sorted by
            minimum priority across all interfaces. Used for virtual key
            generation and overall app ordering.
          - per_interface: Dict mapping interface_name -> list of
            (app_name, filename, priority) tuples sorted by priority.
    """
    apps: set[str] = set()
    iface2app: dict[str, list[tuple[str, str, int]]] = {}

    for app_dir in actions_folder.iterdir():
        if not app_dir.is_dir():
            continue

        app = app_dir.name
        apps.add(app)

        # Find all interfaces that app implements.
        prefix = f"{app}_"
        for entry in app_dir.glob(f"*.{KANATA_EXT}"):
            filename = entry.name
            if not filename.startswith(prefix):
                continue
            remainder = filename[len(prefix) :]
            m = IFACE_PRIORITY_RE.match(remainder)
            if not m:
                continue

            # Pick the interface name and the priority from the filename
            interface = m.group(1)
            priority: int = int(m.group(2)) if m.group(2) else NO_PRIORITY

            # Store implementation for that interface.
            if interface not in iface2app:
                iface2app[interface] = []
            iface2app[interface].append((app, filename, priority))

    # Sort per-interface lists by priority
    for interface in iface2app:
        iface2app[interface].sort(key=lambda x: x[2])

    return (sorted(apps), iface2app)


def iface_kanata_file(
    lines: list[str],
    apps: list[str],
    iface2app: dict[str, list[tuple[str, str, int]]],
    actions_folder: Path,
    kanata_folder: Path,
) -> list[str]:
    """Regenerate the iface section of kanata.kbd.

    Copies all lines up to and including the @iface@ marker, then
    appends:
      - A defvirtualkeys block with one vk_<app> per detected app.
      - Include statements for each per-app action file.

    Note that the includes for the global and actions_*.iface.kbd files are
    NOT generated: they live above the @iface@ marker and are maintained by
    hand, which is what keeps load order under your control. Adding a new
    interface file therefore means adding its (include ...) line yourself —
    forgetting to leaves the file on disk but invisible to kanata.

    Args:
        lines: Original kanata.kbd content as a list of lines (with newlines).
        app_list: List of (app_name, priority) tuples from find_apps.
        per_interface: Dict mapping interface_name -> app file list.
        actions_folder: Path to the actions folder.
        kanata_folder: Path to the kanata config root.

    Returns:
        List of output lines (with newlines) forming the complete kanata.kbd.
    """
    rel_actions = actions_folder.relative_to(kanata_folder)
    out: list[str] = []

    for line in lines:
        out.append(line)

        if not IFACE_SECTION_RE.match(line):
            continue

        # ---- Virtual keys ----
        out.append(
            "\n;; Apps Virtual Keys =====================================================\n"
        )
        out.append("(defvirtualkeys\n")
        for app in apps:
            out.append(f"  vk_{app:<12} XX\n")
        out.append(")\n")

        # ---- Per-app action files ----
        out.append(
            "\n;; Apps' Actions ========================================================\n"
        )
        # Collect all app files
        all_app_files: list[tuple[str, str]] = []
        for iface_apps in iface2app.values():
            for app, filename, _ in iface_apps:
                all_app_files.append((app, filename))
        all_app_files.sort()

        for app, filename in all_app_files:
            out.append(f"(include {rel_actions}/{app}/{filename})\n")
        break

    return out


def load_app_actions(app_name: str, app_file: str, actions_folder: Path) -> set[str]:
    """Load action short names implemented by an app from a per-app file.

    Reads a per-app action file and extracts the short names (without the
    "action_" prefix) of all actions the app implements.

    Args:
        app_name: App name (e.g. "app") used to filter matching lines.
        app_file: Filename of the per-app action file.
        actions_folder: Path to the actions folder (parent of app subdirs).

    Returns:
        Set of action short names (e.g. {"tab_next", "pane_left", ...}).
    """
    actions: set[str] = set()
    path = actions_folder / app_name / app_file
    if not path.exists():
        return actions

    for line in path.read_text().splitlines():
        m = APP_ACTION_RE.match(line.strip())
        if m and m.group(1) == app_name:
            actions.add(m.group(2))
    return actions


def sync_interface_actions(
    interface_file: Path,
    interface_name: str,
    iface2app: dict[str, list[tuple[str, str, int]]],
    actions_folder: Path,
) -> list[str]:
    """Regenerate switch conditions in a single shared action file.

    For each @iface@-tagged action, replaces the switch body with a pair of
    nested switches: one branch, taken when vk_apps_sort_desc is active,
    lists apps in normal priority order; the other (default case) lists them
    reversed. This lets the running config flip app priority at runtime.

    The existing block (whether still in the old flat single-order form, or
    already in the new nested form from a previous sync) is located by
    tracking paren balance from the tagged line, so this is idempotent
    either way. The genuine default/fallback case inside it (e.g.
    "() C-tab break") is extracted and reused verbatim in both branches.

    Args:
        interface_file: Path to the actions_*.iface.kbd file.
        interface_name: Name of the interface (e.g. "omni", "panes").
        iface2app: Dict from find_apps with per-interface app lists.
        actions_folder: Path to the actions folder (parent of app subdirs).

    Returns:
        List of output lines (with newlines) forming the updated action file.
    """
    # Ascending priority order: lowest priority number (highest priority)
    # first — the convention used everywhere else (see NO_PRIORITY). This is
    # the default (vk_apps_sort_desc inactive) branch; its reverse — highest
    # priority number first — is the vk_apps_sort_desc-active branch.
    asc_apps = [(a, f) for a, f, _ in iface2app.get(interface_name, [])]
    desc_apps = asc_apps[::-1]

    # Load implemented actions for each app in this interface
    app_actions: dict[str, set[str]] = {}
    for app, filename in asc_apps:
        app_actions[app] = load_app_actions(app, filename, actions_folder)

    lines = interface_file.read_text().splitlines(keepends=True)
    out: list[str] = []

    i = 0
    while i < len(lines):
        line = lines[i]

        m = IFACE_ACTION_RE.match(line)
        if not m:
            out.append(line)
            i += 1
            continue

        # ---- Process iface action block ----
        action_name = m.group(1)  # action_lctl+b
        short_name = action_name[len(ACTION_PREFIX) :]  # lctl+b

        out.append(line)
        i += 1

        # Consume the rest of the block by paren balance (works whether it's
        # still the old flat form or already the new nested form), capturing
        # the genuine default case and the exact closing line along the way.
        depth = line.count("(") - line.count(")")
        default_line: str | None = None
        block: list[str] = []
        while i < len(lines) and depth > 0:
            cur = lines[i]
            depth += cur.count("(") - cur.count(")")
            if default_line is None:
                dm = DEFAULT_CASE_RE.match(cur)
                if dm:
                    comment = dm.group("comment")
                    default_line = (
                        f"() {dm.group('body')} break"
                        f"{'  ' + comment if comment else ''}\n"
                    )
            block.append(cur)
            i += 1

        if default_line is None:
            raise ValueError(
                f"{interface_file}: no default '() ... break' case found "
                f"for {action_name}"
            )
        closing_line = block[-1] if block else ")\n"

        base_indent = line[: len(line) - len(line.lstrip(" "))]
        wrap_indent = base_indent + "  "
        item_indent = wrap_indent + "  "

        for header, ordered_apps in (
            (f"((input virtual {SORT_DESC_VK}))", desc_apps),
            ("()", asc_apps),
        ):
            out.append(f"{wrap_indent}{header} (switch \n")
            for app, _ in ordered_apps:
                if short_name in app_actions.get(app, set()):
                    out.append(
                        f"{item_indent}((input virtual vk_{app})) "
                        f"${app}_{ACTION_PREFIX}{short_name} break\n"
                    )
            out.append(f"{item_indent}{default_line}")
            out.append(f"{wrap_indent}) break\n")

        out.append(closing_line)

    return out


def ask_confirmation(kanata_file: Path, actions_folder: Path) -> bool:
    """Prompt the user for confirmation before overwriting files.

    Args:
        kanata_file: Path to the kanata.kbd file that will be overwritten.
        actions_folder: Path to the actions folder.

    Returns:
        True if the user confirms, False otherwise.
    """
    answer = (
        input(
            f"This will overwrite {kanata_file} and actions_*.iface.kbd files in {actions_folder}. Continue? [y/N]: "
        )
        .strip()
        .lower()
    )
    return answer in ("y", "yes")


def main(
    force: bool,
    kanata_file: Path,
    actions_folder: Path,
) -> None:
    """Run the sync process.

    Args:
        force: If True, skip confirmation prompt.
        kanata_file: Path to kanata.kbd.
        actions_folder: Path to the actions folder.
    """
    apps, iface2app = find_apps(actions_folder)

    if not apps:
        raise RuntimeError(
            f"No <app>_<name>.{KANATA_EXT} files found in {actions_folder} subdirectories"
        )

    if not force:
        if not ask_confirmation(kanata_file, actions_folder):
            print("Aborted.")
            sys.exit(1)

    # ---- write kanata file ----
    kanata_folder = kanata_file.parent
    text = kanata_file.read_text().splitlines(keepends=True)
    result = iface_kanata_file(text, apps, iface2app, actions_folder, kanata_folder)
    _write_if_changed(kanata_file, "".join(result))

    # ---- write actions/<app>/<app>_*.kbd files ----
    iface_files = actions_folder.glob(f"{IFACE_PREFIX}*{IFACE_SUFFIX}.{KANATA_EXT}")
    for iface_path in iface_files:
        iface_name = iface_path.stem.removeprefix(IFACE_PREFIX).removesuffix(
            IFACE_SUFFIX
        )
        result = sync_interface_actions(
            iface_path, iface_name, iface2app, actions_folder
        )
        _write_if_changed(iface_path, "".join(result))

    print("Files updated successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize kanata configuration files based on detected per-app action files.\n\n"
            "Scans per-app subdirectories of the actions folder for files named\n"
            "<app>_<name>[.<priority>].kbd. For each app found:\n"
            "  - A virtual key (vk_<app>) and includes are added to kanata.kbd.\n"
            "  - Switch conditions are regenerated in each actions_*.iface.kbd file.\n\n"
            "Usage:\n"
            "  ./kanata_sync_apps.py -f\n"
            "  ./kanata_sync_apps.py -f --actions-folder /path/to/actions"
        ),
        formatter_class=argparse.RawTextHelpFormatter,
    )

    _ = parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Overwrite files without asking for confirmation.",
    )

    _ = parser.add_argument(
        "--kanata-file",
        type=Path,
        default=DEFAULT_KANATA_FILE,
        help=f"Path to kanata.kbd (default: {DEFAULT_KANATA_FILE}).",
    )

    _ = parser.add_argument(
        "--actions-folder",
        type=Path,
        default=DEFAULT_ACTIONS_FOLDER,
        help=f"Path to the actions folder (default: {DEFAULT_ACTIONS_FOLDER}).",
    )

    args = parser.parse_args()
    main(
        force=args.force,
        kanata_file=args.kanata_file,
        actions_folder=args.actions_folder,
    )
