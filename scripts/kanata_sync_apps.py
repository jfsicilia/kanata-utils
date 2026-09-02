#!/usr/bin/env python3
"""
Synchronize kanata configuration files based on detected per-app action files.

This script scans per-app subdirectories under actions/ (e.g. actions/app/,
actions/chrome/) for app-specific action files
(<app>_<name>[.<priority>].kbd) and performs two operations:

  1. Regenerates the bottom of kanata.kbd (below the @apps@ marker):
     - Defines a virtual key (vk_<app>) for each detected app.
     - Adds include statements for each per-app action file.

  2. Regenerates the app list inside every "(t! Napp_action name default
     app1 ... appN)" call found anywhere under actions/ (every .kbd file,
     per-app ones included, is scanned the same way; a call's own
     interface is read off its own name, not the file it lives in): N and
     the app1..appN arguments are recomputed from which apps actually
     implement that action (an "<app>_action_<name>" defvar in their own
     per-app file), in priority order. "name" and "default" are left
     untouched — this is the only thing the script auto-generates, the
     app-dispatch plumbing (including the live vk_apps_sort_desc priority
     flip) lives once in the Napp_action templates themselves
     (templates.kbd).

App priority per interface is controlled by the optional numeric index in
the filename (e.g. app_groups.1.kbd = highest priority for groups
interface). Lower numbers come first in the app list; files without an
index are checked last, after every app that does set a priority. Apps
that share a priority (in particular every app with no index) are ordered
alphabetically by app name, so the result is deterministic and does not
depend on filesystem directory order.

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

ACTION_PREFIX = "action_"

# Matches the start of a "(t! Napp_action name default app1 ... appN)" call,
# e.g. "(t! 2app_action action_lctl+a XX nvim obsidian)". Accepts either
# spelling kanata allows for invoking a template ("t!" / "template-expand").
NAPP_CALL_START_RE = re.compile(r"\((?:t!|template-expand)\s+(\d+)app_action\s+")

# Matches an app-prefixed action in an app file, e.g.:
#   app_action_tab_next  (macro esc ...)
# group(1) = app name, group(2) = action short name (e.g. "tab_next")
APP_ACTION_RE = re.compile(r"^\s*(\w+)_action_(.+?)\s")

# Matches the @apps@ section marker in kanata.kbd.
APPS_SECTION_RE = re.compile(r";;\s+@apps@")

# Matches the interface name and optional priority from a per-app filename
# after stripping the <app>_ prefix, e.g.:
#   "omni.kbd"           -> iface="omni", priority=None
#   "groups.1.kbd"       -> iface="groups", priority="1"
#   "!lctl|select.kbd"   -> iface="!lctl|select", priority=None
# "!" and "|" are part of interface names: an interface reachable only while
# a physical modifier is held shares that modifier's file, named
# "<!mod>|<domain>" (see the layers/ and actions/ naming conventions).
PRIORITY_RE = re.compile(r"^([\w!|]+)(?:\.(\d+))?\.kbd$")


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

    # Sort the directory walk: iterdir() yields entries in filesystem order,
    # which is arbitrary and drifts as app dirs are added/removed/recreated
    # (git checkouts, worktrees, ...). Without this, equal-priority apps in a
    # Napp_action call would be ordered by that unstable filesystem order.
    for app_dir in sorted(actions_folder.iterdir()):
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
            m = PRIORITY_RE.match(remainder)
            if not m:
                continue

            # Pick the interface name and the priority from the filename
            interface = m.group(1)
            priority: int = int(m.group(2)) if m.group(2) else NO_PRIORITY

            # Store implementation for that interface.
            if interface not in iface2app:
                iface2app[interface] = []
            iface2app[interface].append((app, filename, priority))

    # Sort per-interface lists by priority, then by app name so apps that
    # share a priority (i.e. every app with no explicit .<N> index) keep a
    # stable, deterministic order instead of falling back to filesystem order.
    for apps_for_iface in iface2app.values():
        apps_for_iface.sort(key=lambda x: (x[2], x[0]))

    return (sorted(apps), iface2app)


def apps_kanata_file(
    lines: list[str],
    apps: list[str],
    iface2app: dict[str, list[tuple[str, str, int]]],
    actions_folder: Path,
    kanata_folder: Path,
) -> list[str]:
    """Regenerate the apps section of kanata.kbd.

    Copies all lines up to and including the @apps@ marker, then
    appends:
      - A defvirtualkeys block with one vk_<app> per detected app.
      - Include statements for each per-app action file.

    Note that the includes for the global actions_*.kbd files (the shared
    ones holding Napp_action calls, plus anything else hand-written) are
    NOT generated: they live above the @apps@ marker and are maintained by
    hand, which is what keeps load order under your control. Adding a new
    one therefore means adding its (include ...) line yourself — forgetting
    to leaves the file on disk but invisible to kanata.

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

        if not APPS_SECTION_RE.match(line):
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


def _skip_string(text: str, i: int) -> int:
    """Given `text[i]` == '"', return the index just past the closing quote."""
    j = i + 1
    while j < len(text) and text[j] != '"':
        j += 1
    return j + 1


def _find_matching_paren(text: str, open_pos: int) -> int:
    """Given `text[open_pos]` == '(', return the index of its matching ')'.

    Skips over ";;..." comments and quoted-string contents so a stray paren
    character inside either doesn't throw off the depth count.
    """
    depth = 0
    i = open_pos
    n = len(text)
    while i < n:
        c = text[i]
        if c == ";" and i + 1 < n and text[i + 1] == ";":
            nl = text.find("\n", i)
            i = nl if nl != -1 else n
            continue
        if c == '"':
            i = _skip_string(text, i)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced parens")


def _next_token(text: str, i: int, end: int) -> tuple[int, int] | None:
    """The (start, stop) span of the next token in text[i:end], or None.

    A "token" is an atom, a quoted string, or a fully-parenthesized nested
    expression (e.g. a "(push-msg ...)" default) — each treated as a single
    span so it round-trips verbatim regardless of what it contains.
    Skips leading whitespace and ";;..." comments.
    """
    while i < end:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if c == ";" and i + 1 < end and text[i + 1] == ";":
            nl = text.find("\n", i)
            i = nl if (nl != -1 and nl < end) else end
            continue
        break
    if i >= end:
        return None
    if text[i] == "(":
        close = _find_matching_paren(text, i)
        return (i, close + 1)
    if text[i] == '"':
        return (i, _skip_string(text, i))
    j = i
    while j < end and not text[j].isspace() and text[j] not in "()":
        j += 1
    return (i, j)


def _mask_comments(text: str) -> str:
    """Blank out ';;...' comment bodies (keeping the newline), same length.

    Used only to find where real Napp_action calls start — a call spelled
    out inside a documentation comment (e.g. "; (t! 2app_action ...)" as an
    example) must not be mistaken for one to rewrite. Quoted-string
    contents are left untouched (skipped) so a literal ";;" inside a
    default's push-msg string isn't treated as a comment start.
    """
    out = list(text)
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i = _skip_string(text, i)
            continue
        if c == ";" and i + 1 < n and text[i + 1] == ";":
            j = i
            while j < n and text[j] != "\n":
                out[j] = " "
                j += 1
            i = j
            continue
        i += 1
    return "".join(out)


# Per-app files are named after the interface they implement
# (<app>_<interface>[.<priority>].kbd, see PRIORITY_RE) — normally
# the same string as an action's own top-level "+"-segment. lsft/rsft are
# the one documented exception: both share a single per-app "sft" file
# (layer_sft.kbd covers "lsft" and "rsft" together) rather than each
# having their own, so an action's top segment has to be folded to match.
_MERGED_INTERFACES = {"lsft": "sft", "rsft": "sft"}


def _interface_for(short_name: str) -> str:
    """The per-app-file interface name an action's own name maps to.

    Args:
        short_name: An action's name with the "action_" prefix already
            stripped, e.g. "omni+c" or "lsft+ent".

    Returns:
        The interface name to look up in iface2app / per-app filenames,
        e.g. "omni" or "sft" (see _MERGED_INTERFACES).
    """
    top = short_name.split("+", 1)[0]
    return _MERGED_INTERFACES.get(top, top)


def sync_napp_actions_in_file(
    path: Path,
    iface2app: dict[str, list[tuple[str, str, int]]],
    actions_folder: Path,
) -> str:
    """Regenerate the app list of every Napp_action call found in `path`.

    Finds each "(t! Napp_action name default app1 ... appN)" call (see
    NAPP_CALL_START_RE) — wherever it lives, this is no longer limited to
    a dedicated ".iface.kbd" file type — and rewrites its template name
    (N) and app1..appN arguments from which apps currently implement that
    action, in priority order. "name" and "default" are copied through
    verbatim (byte-for-byte, whatever they contain — including a nested
    expression like "(push-msg ...)") so this never reformats hand-written
    content, only the app list.

    A call's own interface (e.g. "omni" for "action_omni+c", "!lctl|select"
    for "action_!lctl|select+spc") is read off its own name (see
    _interface_for) rather than assumed from the file it's found in, so a
    file is never required to hold calls for only one interface.

    Args:
        path: Path to a .kbd file under actions/ (any of them — per-app
            files are scanned the same way, they just won't match).
        iface2app: Dict from find_apps with per-interface app lists.
        actions_folder: Path to the actions folder (parent of app subdirs).

    Returns:
        The updated file content.
    """
    text = path.read_text()
    if "app_action" not in text:
        return text  # cheap skip: no possible NAPP_CALL_START_RE match

    scan_text = _mask_comments(text)
    replacements: list[tuple[int, int, str]] = []

    # Cache per-interface (app, filename) lists and their implemented
    # actions across calls in this file — a file isn't limited to one
    # interface anymore, but most calls sharing one still shouldn't repeat
    # the per-app file reads.
    interfaces: dict[str, tuple[list[tuple[str, str]], dict[str, set[str]]]] = {}

    def apps_for_interface(interface_name: str):
        cached = interfaces.get(interface_name)
        if cached is not None:
            return cached
        # Ascending priority order: lowest priority number (highest
        # priority) first — the convention used everywhere else (see
        # NO_PRIORITY).
        asc_apps = [(a, f) for a, f, _ in iface2app.get(interface_name, [])]
        app_actions = {
            app: load_app_actions(app, filename, actions_folder)
            for app, filename in asc_apps
        }
        interfaces[interface_name] = (asc_apps, app_actions)
        return asc_apps, app_actions

    for m in NAPP_CALL_START_RE.finditer(scan_text):
        call_start = m.start()
        call_end = _find_matching_paren(text, call_start) + 1
        pos = m.end()

        name_span = _next_token(text, pos, call_end)
        if name_span is None:
            raise ValueError(f"{path}: malformed call at {call_start}")
        default_span = _next_token(text, name_span[1], call_end)
        if default_span is None:
            raise ValueError(f"{path}: missing default for call at {call_start}")

        name_text = text[name_span[0] : name_span[1]]
        default_text = text[default_span[0] : default_span[1]]
        short_name = name_text.removeprefix(ACTION_PREFIX)
        interface_name = _interface_for(short_name)

        asc_apps, app_actions = apps_for_interface(interface_name)
        new_apps = [
            app for app, _ in asc_apps if short_name in app_actions.get(app, set())
        ]

        new_call = (
            f"(t! {len(new_apps)}app_action {name_text} {default_text}"
            + "".join(f" {app}" for app in new_apps)
            + ")"
        )
        replacements.append((call_start, call_end, new_call))

    out: list[str] = []
    prev_end = 0
    for start, end, new_call in replacements:
        out.append(text[prev_end:start])
        out.append(new_call)
        prev_end = end
    out.append(text[prev_end:])

    return "".join(out)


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
            f"This will overwrite {kanata_file} and any Napp_action calls "
            f"under {actions_folder}. Continue? [y/N]: "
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

    if not force and not ask_confirmation(kanata_file, actions_folder):
        print("Aborted.")
        sys.exit(1)

    # ---- write kanata file ----
    kanata_folder = kanata_file.parent
    text = kanata_file.read_text().splitlines(keepends=True)
    result = apps_kanata_file(text, apps, iface2app, actions_folder, kanata_folder)
    _write_if_changed(kanata_file, "".join(result))

    # ---- regenerate Napp_action calls, wherever they live under actions/ ----
    for path in sorted(actions_folder.rglob(f"*.{KANATA_EXT}")):
        result = sync_napp_actions_in_file(path, iface2app, actions_folder)
        _write_if_changed(path, result)

    print("Files updated successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=(
            "Synchronize kanata configuration files based on detected per-app action files.\n\n"
            "Scans per-app subdirectories of the actions folder for files named\n"
            "<app>_<name>[.<priority>].kbd. For each app found:\n"
            "  - A virtual key (vk_<app>) and includes are added to kanata.kbd.\n"
            "  - Napp_action app lists are regenerated wherever they're found\n"
            "    under actions/.\n\n"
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
