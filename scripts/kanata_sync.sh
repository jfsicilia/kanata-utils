#!/usr/bin/env bash
#
# Orchestrates kanata sync: regenerates virtual keys and switch conditions,
# then syncs per-app action files with their interface definitions.
#
# Usage:
#   ./kanata_sync.sh          # incremental interface sync
#   ./kanata_sync.sh -f       # force full interface sync

set -euo pipefail

echo "Syncing kanata apps and actions..."
kanata_sync_apps.py -f

echo "Add non implemented actions as comments..."
kanata_sync_all_apps_interfaces.sh "$@"

echo "Generating help files..."
kanata_gen_help.py

echo "Refocusing active window..."
sleep 0.5

# Find correct qdbus binary
QDBUS=$(command -v qdbus6 || command -v qdbus || true)
[[ -z "$QDBUS" ]] && {
    echo "qdbus not found" >&2
    exit 1
}

SCRIPT=$(mktemp /tmp/kwin-refocus-XXXXXX.js)
cat >"$SCRIPT" <<'EOF'
// Force a focus-out/focus-in on the active window
var w = workspace.activeWindow;
if (w) {
    w.minimized = true;
    w.minimized = false;
    workspace.activeWindow = w;
}
EOF

ID=$("$QDBUS" org.kde.KWin /Scripting org.kde.kwin.Scripting.loadScript "$SCRIPT")
"$QDBUS" org.kde.KWin "/Scripting/Script$ID" org.kde.kwin.Script.run
"$QDBUS" org.kde.KWin "/Scripting/Script$ID" org.kde.kwin.Script.stop
rm -f "$SCRIPT"
