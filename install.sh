#!/bin/bash
set -euo pipefail

# --- Path Definitions (XDG Standards) ---
BIN_DIR="$HOME/.local/bin"
CONFIG_DIR="$HOME/.config/kanata"
SERVICE_DIR="$HOME/.config/systemd/user"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "🚀 Starting Kanata installation..."

# 1. Create directory structure
mkdir -p "$BIN_DIR" "$SERVICE_DIR"

# 2. Download latest kanata binary
echo ""
echo "📦 Downloading latest kanata binary..."
KANATA_VERSION=$(curl -s https://api.github.com/repos/jtroo/kanata/releases/latest | grep -oP '"tag_name": "\K[^"]+')
if [ -z "$KANATA_VERSION" ]; then
    echo "❌ Error: could not determine latest kanata version (GitHub API unreachable?)."
    exit 1
fi
echo "   Version: $KANATA_VERSION"
curl -L -o /tmp/kanata.zip \
    "https://github.com/jtroo/kanata/releases/download/$KANATA_VERSION/linux-binaries-x64.zip"
unzip -o /tmp/kanata.zip kanata_linux_cmd_allowed_x64 -d "$BIN_DIR"
chmod +x "$BIN_DIR/kanata_linux_cmd_allowed_x64"
ln -sf "$BIN_DIR/kanata_linux_cmd_allowed_x64" "$BIN_DIR/kanata"
rm /tmp/kanata.zip
echo "✅ Kanata binary installed to $BIN_DIR"

# 3. Install sync scripts
echo ""
echo "📦 Installing kanata sync scripts..."
cp "$SCRIPT_DIR/scripts/kanata_sync"* "$BIN_DIR/"
chmod +x "$BIN_DIR/kanata_sync"*
echo "✅ Sync scripts installed to $BIN_DIR"

# 4. Set up uinput permissions (requires sudo)
echo ""
echo "🔧 Setting up uinput permissions (requires sudo)..."
sudo groupdel uinput 2>/dev/null || true   # recreate as system group
sudo groupadd --system uinput
sudo usermod -aG input "$USER"
sudo usermod -aG uinput "$USER"
sudo modprobe uinput
sudo tee /etc/udev/rules.d/99-input.rules > /dev/null <<'EOF'
KERNEL=="uinput", MODE="0660", GROUP="uinput", OPTIONS+="static_node=uinput"
EOF
echo "✅ uinput permissions configured"
echo "⚠️  A reboot is needed for group membership and udev rules to take effect."

# 5. Link kanata config (do not overwrite existing)
echo ""
echo "📦 Deploying kanata configuration..."
if [ -e "$CONFIG_DIR" ]; then
    echo "⚠️  $CONFIG_DIR already exists — skipping to avoid overwriting your settings."
    echo "   To link manually: ln -sf \"$SCRIPT_DIR/config\" \"$CONFIG_DIR\""
else
    ln -sf "$SCRIPT_DIR/config" "$CONFIG_DIR"
    echo "✅ Config linked: $CONFIG_DIR -> $SCRIPT_DIR/config"
fi

# 6. Install systemd service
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
