#!/bin/bash
set -e          # Exit immediately if any command returns a non-zero exit code
set -u          # Treat unset variables as errors (instead of expanding to empty string)
set -o pipefail # A pipeline fails if ANY command in it fails (not just the last one)

# --- Path Definitions (XDG Standards) ---
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="$HOME/.config/kanata"
SERVICE_DIR="$HOME/.config/systemd/user"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "🚀 Starting Kanata-Utils installation..."

# 1. Create directory structure
mkdir -p "$BIN_DIR" "$SERVICE_DIR"

# 2. Install sync scripts
echo ""
echo "📦 Installing kanata sync scripts..."
cp "$SCRIPT_DIR/scripts/kanata_sync"* "$BIN_DIR/"
chmod +x "$BIN_DIR/kanata_sync"*
echo "✅ Sync scripts installed to $BIN_DIR"

# 3. Link kanata config (do not overwrite existing)
echo ""
echo "📦 Deploying kanata configuration..."
if [ -e "$CONFIG_DIR" ]; then
    echo "⚠️  $CONFIG_DIR already exists — skipping to avoid overwriting your settings."
    echo "   To link manually: ln -sf \"$SCRIPT_DIR/config\" \"$CONFIG_DIR\""
else
    mkdir -p "$CONFIG_DIR"
    cp -R "$SCRIPT_DIR/config" "$CONFIG_DIR"
    echo "✅ Template Config copied to $CONFIG_DIR"
fi

# 4. Install systemd service
echo ""
echo "📦 Installing systemd user service..."
cp "$SCRIPT_DIR/service/kanata.service" "$SERVICE_DIR/"
systemctl --user daemon-reload
echo "✅ Service file installed to $SERVICE_DIR"

echo ""
echo "--------------------------------------------------"
echo "🎉 Installation complete!"
echo "   Enable and start: systemctl --user enable --now kanata.service"
echo "   Check status:     systemctl --user status kanata.service"
echo "   Follow logs:      journalctl --user -u kanata.service -f"
echo "--------------------------------------------------"
