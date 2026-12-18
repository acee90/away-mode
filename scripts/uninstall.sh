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
  --purge      Also remove ~/.config/away-mode, udev rules, and vkms module config
HELP
      exit 0
      ;;
    --purge)
      PURGE=1
      ;;
  esac
done

run_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  elif sudo -n true 2>/dev/null; then
    sudo "$@"
  elif [ -r /dev/tty ]; then
    sudo "$@" < /dev/tty
  else
    return 1
  fi
}

echo "[1/4] Turning the physical monitor ON and stopping the service..."
if command -v away-mode >/dev/null 2>&1; then
  away-mode off 2>/dev/null || true
elif [ -x "${HOME}/.local/bin/away-mode" ]; then
  "${HOME}/.local/bin/away-mode" off 2>/dev/null || true
fi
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
  else
    run_sudo rm -f /usr/local/bin/away-mode /usr/local/bin/away-mode-mcp || true
  fi
fi

echo "[3/4] Removing installed files..."
rm -rf "${HOME}/.local/share/away-mode"
rm -f "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/away-mode.sock"

echo "[4/4] Cleaning configuration & system rules..."
if [ "${PURGE}" -eq 1 ]; then
  rm -rf "${HOME}/.config/away-mode"
  if [ -f /etc/udev/rules.d/99-away-mode-input.rules ] || [ -f /etc/udev/rules.d/99-away-mode-rapl.rules ] || [ -f /etc/udev/rules.d/99-away-mode-hwmon.rules ]; then
    run_sudo rm -f /etc/udev/rules.d/99-away-mode-input.rules /etc/udev/rules.d/99-away-mode-rapl.rules /etc/udev/rules.d/99-away-mode-hwmon.rules || true
    run_sudo udevadm control --reload-rules || true
  fi
  if [ -f /etc/modules-load.d/away-mode-vkms.conf ]; then
    run_sudo rm -f /etc/modules-load.d/away-mode-vkms.conf || true
    run_sudo modprobe -r vkms 2>/dev/null || true
  fi
  echo "Removed config, udev rule, and vkms module config (--purge)."
else
  echo "Kept ~/.config/away-mode and system rules (pass --purge to remove everything)."
fi

echo "away-mode uninstalled."
