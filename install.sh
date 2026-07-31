#!/bin/bash
set -e          # Exit immediately if any command returns a non-zero exit code
set -u          # Treat unset variables as errors (instead of expanding to empty string)
set -o pipefail # A pipeline fails if ANY command in it fails (not just the last one)

# --- Path Definitions (XDG Standards) ---
# The kanata config itself is NOT installed from here: it lives in its own
# repo and is expected to be linked to ~/.config/kanata beforehand.
BIN_DIR="$HOME/.local/bin"
SERVICE_DIR="$HOME/.config/systemd/user"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "🚀 Starting Kanata-Utils installation..."

# 1. Create directory structure
mkdir -p "$BIN_DIR" "$SERVICE_DIR"

# 2. Install scripts
echo ""
echo "📦 Installing kanata scripts..."
cp "$SCRIPT_DIR/scripts/kanata_"* "$BIN_DIR/"
chmod +x "$BIN_DIR/kanata_"*
echo "✅ Kanata scripts installed to $BIN_DIR"

# 3. Install systemd service
echo ""
echo "📦 Installing systemd user service..."
cp "$SCRIPT_DIR/service/kanata.service" "$SERVICE_DIR/"
systemctl --user daemon-reload
echo "✅ Service file installed to $SERVICE_DIR"

echo ""
echo "--------------------------------------------------"
echo "🎉 Installation complete!"
echo "   Link your config: ln -s <your-kanata-config-repo> ~/.config/kanata"
echo "   Enable and start: systemctl --user enable --now kanata.service"
echo "   Check status:     systemctl --user status kanata.service"
echo "   Follow logs:      journalctl --user -u kanata.service -f"
echo "--------------------------------------------------"
