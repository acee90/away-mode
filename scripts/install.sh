#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"

echo "[1/4] Installing away-mode package..."
python3 -m pip install --user --break-system-packages -e "${REPO_DIR}" 2>/dev/null \
  || python3 -m pip install --user -e "${REPO_DIR}"

echo "[2/4] Initializing configuration..."
"${HOME}/.local/bin/away-mode" init-config

echo "[3/5] Installing systemd --user service..."
mkdir -p "${SYSTEMD_USER_DIR}"
cp "${REPO_DIR}/systemd/away-mode.service" "${SYSTEMD_USER_DIR}/away-mode.service"
systemctl --user daemon-reload
systemctl --user enable --now away-mode.service

echo "[4/5] Installing desktop application entry..."
APP_DIR="${HOME}/.local/share/applications"
mkdir -p "${APP_DIR}"
sed "s|^Exec=.*|Exec=${HOME}/.local/bin/away-mode gui|" "${REPO_DIR}/desktop/away-mode.desktop" > "${APP_DIR}/away-mode.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APP_DIR}" || true

if [ ! -e /usr/local/bin/away-mode ]; then
  if [ -w /usr/local/bin ]; then
    ln -sf "${HOME}/.local/bin/away-mode" /usr/local/bin/away-mode
  else
    echo "NOTE: For non-interactive SSH commands (e.g. 'ssh host away-mode on'), link the CLI to /usr/local/bin:"
    echo "  sudo ln -sf \"${HOME}/.local/bin/away-mode\" /usr/local/bin/away-mode"
  fi
fi

echo "[5/5] Checking input group membership for physical failsafe..."
if ! id -nG "${USER}" | tr ' ' '\n' | grep -qx "input"; then
  echo ""
  echo "NOTE: User '${USER}' is not in the 'input' group."
  echo "To enable physical mouse/keyboard failsafe detection, run:"
  echo "  sudo usermod -aG input ${USER}"
  echo "  sudo cp \"${REPO_DIR}/systemd/99-away-mode-input.rules\" /etc/udev/rules.d/"
  echo "  sudo udevadm control --reload-rules && sudo udevadm trigger"
  echo "Then log out and log back in."
fi

if ! python3 -c "import gi; gi.require_version('AyatanaAppIndicator3', '0.1')" 2>/dev/null; then
  echo ""
  echo "NOTE: For the Ubuntu top status bar icon & toggle menu, install Ayatana AppIndicator:"
  echo "  sudo apt-get install -y gir1.2-ayatanaappindicator3-0.1"
fi

echo "Done! Check status with: systemctl --user status away-mode.service"
