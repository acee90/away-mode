#!/usr/bin/env bash
set -euo pipefail

PURGE=0
for arg in "$@"; do
  case "${arg}" in
    -h|--help)
      cat <<'HELP'
Usage: uninstall.sh [OPTIONS]

Uninstall away-mode service, launchers, and desktop entry.

Options:
  -h, --help   Show this help message and exit
  --purge      Also remove ~/.config/away-mode and /etc/udev/rules.d/99-away-mode-input.rules
HELP
      exit 0
      ;;
    --purge)
      PURGE=1
      ;;
  esac
done

echo "[1/4] Stopping and disabling systemd --user service..."
systemctl --user stop away-mode.service 2>/dev/null || true
systemctl --user disable away-mode.service 2>/dev/null || true
rm -f "${HOME}/.config/systemd/user/away-mode.service"
systemctl --user daemon-reload 2>/dev/null || true

echo "[2/4] Removing desktop entry and launchers..."
rm -f "${HOME}/.local/share/applications/away-mode.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${HOME}/.local/share/applications" 2>/dev/null || true
rm -f "${HOME}/.local/bin/away-mode" "${HOME}/.local/bin/away-mode-mcp"

if [ -L /usr/local/bin/away-mode ] || [ -L /usr/local/bin/away-mode-mcp ]; then
  if [ -w /usr/local/bin ]; then
    rm -f /usr/local/bin/away-mode /usr/local/bin/away-mode-mcp
  elif sudo -n true 2>/dev/null; then
    sudo rm -f /usr/local/bin/away-mode /usr/local/bin/away-mode-mcp
  elif [ -r /dev/tty ]; then
    sudo rm -f /usr/local/bin/away-mode /usr/local/bin/away-mode-mcp < /dev/tty || true
  fi
fi

echo "[3/4] Removing installed files..."
rm -rf "${HOME}/.local/share/away-mode"

echo "[4/4] Cleaning configuration..."
if [ "${PURGE}" -eq 1 ]; then
  rm -rf "${HOME}/.config/away-mode"
  if [ -f /etc/udev/rules.d/99-away-mode-input.rules ]; then
    if sudo -n true 2>/dev/null; then
      sudo rm -f /etc/udev/rules.d/99-away-mode-input.rules && sudo udevadm control --reload-rules || true
    elif [ -r /dev/tty ]; then
      sudo rm -f /etc/udev/rules.d/99-away-mode-input.rules < /dev/tty && sudo udevadm control --reload-rules < /dev/tty || true
    fi
  fi
  echo "Removed config and udev rule (--purge)."
else
  echo "Kept ~/.config/away-mode (pass --purge to remove config as well)."
fi

echo "away-mode uninstalled."
