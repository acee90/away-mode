#!/usr/bin/env bash
set -euo pipefail

for arg in "$@"; do
  case "${arg}" in
    -h|--help)
      cat <<'HELP'
Usage: install.sh [OPTIONS]

Install or update the native Rust away-mode binary on Ubuntu Desktop.

Options:
  -h, --help        Show this help message and exit
  --uninstall       Uninstall away-mode (use --purge to also remove config)
  --purge           Used with --uninstall to remove ~/.config/away-mode and udev rules

Environment variables:
  AWAY_MODE_RELAY_URL         Pre-configure [relay] url in config.toml
  AWAY_MODE_RELEASE_BASE_URL  Override release download base URL
  AWAY_MODE_BINARY_PATH       Install from a local binary path instead of downloading
HELP
      exit 0
      ;;
    --uninstall)
      UNINSTALL_URL="https://raw.githubusercontent.com/acee90/away-mode/main/scripts/uninstall.sh"
      SCRIPT_SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" 2>/dev/null && pwd || true)"
      if [ -n "${SCRIPT_SELF_DIR}" ] && [ -f "${SCRIPT_SELF_DIR}/uninstall.sh" ]; then
        exec bash "${SCRIPT_SELF_DIR}/uninstall.sh" "$@"
      else
        exec bash <(curl -fsSL "${UNINSTALL_URL}") "$@"
      fi
      ;;
  esac
done

RELAY_URL="${AWAY_MODE_RELAY_URL:-https://away-mode-relay.outshinelee.workers.dev}"
RELEASE_BASE_URL="${AWAY_MODE_RELEASE_BASE_URL:-${RELAY_URL%/}/releases/latest}"
INSTALL_BASE="${HOME}/.local/share/away-mode"
BIN_DIR="${HOME}/.local/bin"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"
APP_DIR="${HOME}/.local/share/applications"
CONFIG_PATH="${HOME}/.config/away-mode/config.toml"

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"
if [ "${OS_NAME}" != "Linux" ]; then
  echo "Error: Unsupported OS '${OS_NAME}'. install.sh supports Linux Desktop only." >&2
  exit 1
fi
case "${ARCH_NAME}" in
  x86_64|amd64)
    ASSET_NAME="away-mode-linux-x86_64"
    ;;
  *)
    echo "Error: Unsupported CPU architecture '${ARCH_NAME}'. Prebuilt binaries currently support x86_64." >&2
    exit 1
    ;;
esac

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT
DOWNLOADED_BIN="${TMP_DIR}/${ASSET_NAME}"

if [ -n "${AWAY_MODE_BINARY_PATH:-}" ]; then
  if [ ! -f "${AWAY_MODE_BINARY_PATH}" ]; then
    echo "Error: AWAY_MODE_BINARY_PATH not found: ${AWAY_MODE_BINARY_PATH}" >&2
    exit 1
  fi
  echo "[1/6] Using local binary at ${AWAY_MODE_BINARY_PATH}..."
  cp "${AWAY_MODE_BINARY_PATH}" "${DOWNLOADED_BIN}"
else
  if ! command -v curl >/dev/null 2>&1; then
    echo "Error: curl is required to download away-mode." >&2
    exit 1
  fi
  echo "[1/6] Downloading ${ASSET_NAME} from ${RELEASE_BASE_URL}..."
  curl -fsSL --retry 3 "${RELEASE_BASE_URL%/}/${ASSET_NAME}" -o "${DOWNLOADED_BIN}"
  if curl -fsSL --retry 2 "${RELEASE_BASE_URL%/}/SHA256SUMS.txt" -o "${TMP_DIR}/SHA256SUMS.txt" 2>/dev/null; then
    EXPECTED_HASH="$(awk -v f="${ASSET_NAME}" '$2 == f || $2 == ("*" f) { print $1; exit }' "${TMP_DIR}/SHA256SUMS.txt")"
    if [ -n "${EXPECTED_HASH}" ] && command -v sha256sum >/dev/null 2>&1; then
      ACTUAL_HASH="$(sha256sum "${DOWNLOADED_BIN}" | awk '{print $1}')"
      if [ "${EXPECTED_HASH}" != "${ACTUAL_HASH}" ]; then
        echo "Error: SHA-256 checksum mismatch for ${ASSET_NAME}!" >&2
        echo "  Expected: ${EXPECTED_HASH}" >&2
        echo "  Actual  : ${ACTUAL_HASH}" >&2
        exit 1
      fi
      echo "Verified SHA-256 checksum (${ACTUAL_HASH:0:12}...)"
    fi
  fi
fi

echo "[2/6] Installing away-mode binary into ${BIN_DIR}..."
mkdir -p "${BIN_DIR}"
cp "${DOWNLOADED_BIN}" "${BIN_DIR}/away-mode.new"
chmod 0755 "${BIN_DIR}/away-mode.new"
mv -f "${BIN_DIR}/away-mode.new" "${BIN_DIR}/away-mode"

cat > "${BIN_DIR}/away-mode-mcp" <<EOF
#!/usr/bin/env bash
exec "${BIN_DIR}/away-mode" mcp "\$@"
EOF
chmod 0755 "${BIN_DIR}/away-mode-mcp"

# Clean up legacy Python checkout/venv while keeping SQLite history and device identity intact
if [ -d "${INSTALL_BASE}/repo" ] || [ -d "${INSTALL_BASE}/venv" ]; then
  rm -rf "${INSTALL_BASE}/repo" "${INSTALL_BASE}/venv"
fi

echo "[3/6] Initializing configuration..."
FIRST_INSTALL=0
if [ ! -f "${CONFIG_PATH}" ]; then
  FIRST_INSTALL=1
fi
"${BIN_DIR}/away-mode" init-config
if [ -n "${AWAY_MODE_RELAY_URL:-}" ] && [ -f "${CONFIG_PATH}" ]; then
  TARGET_URL="${AWAY_MODE_RELAY_URL%/}"
  TMP_CFG="${TMP_DIR}/config.toml.new"
  awk -v url="${TARGET_URL}" '
    BEGIN { in_relay = 0; seen_relay = 0; replaced = 0 }
    /^[[:space:]]*\[/ {
      if (in_relay && !replaced) {
        print "url = \"" url "\""
        replaced = 1
      }
      in_relay = ($0 ~ /^[[:space:]]*\[relay\][[:space:]]*$/)
      if (in_relay) seen_relay = 1
      print
      next
    }
    in_relay && $0 ~ /^[[:space:]]*url[[:space:]]*=/ {
      print "url = \"" url "\""
      replaced = 1
      next
    }
    { print }
    END {
      if (!seen_relay) {
        print ""
        print "[relay]"
        print "url = \"" url "\""
      } else if (in_relay && !replaced) {
        print "url = \"" url "\""
      }
    }
  ' "${CONFIG_PATH}" > "${TMP_CFG}"
  mv -f "${TMP_CFG}" "${CONFIG_PATH}"
  echo "Configured relay URL: ${TARGET_URL}"
fi

echo "[4/6] Installing systemd --user service..."
mkdir -p "${SYSTEMD_USER_DIR}"
cat > "${SYSTEMD_USER_DIR}/away-mode.service" <<'EOF'
[Unit]
Description=Ubuntu Remote Control Mode & Physical Monitor Failsafe
Documentation=https://github.com/acee90/away-mode
After=graphical-session.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart=%h/.local/bin/away-mode daemon
Restart=always
RestartSec=3
PassEnvironment=DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS XDG_SESSION_TYPE XDG_CURRENT_DESKTOP XDG_RUNTIME_DIR

[Install]
WantedBy=graphical-session.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now away-mode.service

echo "[5/6] Installing desktop application entry..."
mkdir -p "${APP_DIR}"
cat > "${APP_DIR}/away-mode.desktop" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Away Mode
GenericName=Remote Control & Monitor Settings
Comment=우분투 PC 모니터 켜기·끄기 및 절전 설정
Exec=${BIN_DIR}/away-mode gui
Icon=preferences-desktop-remote-desktop
Terminal=false
Categories=Settings;System;Utility;
Keywords=remote;monitor;display;away;rustdesk;sunshine;
StartupNotify=true
EOF
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APP_DIR}" || true

if [ ! -e /usr/local/bin/away-mode ] && [ -w /usr/local/bin ]; then
  ln -sf "${BIN_DIR}/away-mode" /usr/local/bin/away-mode
  ln -sf "${BIN_DIR}/away-mode-mcp" /usr/local/bin/away-mode-mcp
fi

echo "[6/6] Applying input device permissions & CLI symlinks..."
NEED_INPUT=0
if ! id -nG "${USER}" | tr ' ' '\n' | grep -qx "input" || [ ! -f /etc/udev/rules.d/99-away-mode-input.rules ]; then
  NEED_INPUT=1
fi
NEED_SYMLINK=0
if [ ! -e /usr/local/bin/away-mode ]; then
  NEED_SYMLINK=1
fi
NEED_VKMS=0
if [ -d /sys/class/drm ] && ! ls /sys/class/drm/card*-Virtual-* >/dev/null 2>&1; then
  if modinfo vkms >/dev/null 2>&1 && [ ! -f /etc/modules-load.d/away-mode-vkms.conf ]; then
    NEED_VKMS=1
  fi
fi
NEED_RAPL=0
if [ -e /sys/class/powercap/intel-rapl:0/energy_uj ]; then
  if [ ! -r /sys/class/powercap/intel-rapl:0/energy_uj ] || [ ! -f /etc/udev/rules.d/99-away-mode-rapl.rules ]; then
    NEED_RAPL=1
  fi
fi
NEED_HWMON=0
if ls /sys/class/hwmon/hwmon*/pwm[0-9] >/dev/null 2>&1; then
  if [ ! -f /etc/udev/rules.d/99-away-mode-hwmon.rules ]; then
    NEED_HWMON=1
  else
    for pwm_file in /sys/class/hwmon/hwmon*/pwm[0-9]; do
      if [ -e "${pwm_file}" ] && [ ! -w "${pwm_file}" ]; then
        NEED_HWMON=1
        break
      fi
    done
  fi
fi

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

if [ "${NEED_INPUT}" -eq 1 ] || [ "${NEED_SYMLINK}" -eq 1 ] || [ "${NEED_VKMS}" -eq 1 ] || [ "${NEED_RAPL}" -eq 1 ] || [ "${NEED_HWMON}" -eq 1 ]; then
  if [ "${NEED_INPUT}" -eq 1 ]; then
    run_sudo usermod -aG input "${USER}" || true
    printf '%s\n' '# Allow members of the '\''input'\'' group (and active local session via uaccess) to read /dev/input/event*' \
      'SUBSYSTEM=="input", KERNEL=="event*", MODE="0660", GROUP="input", TAG+="uaccess"' \
      | run_sudo tee /etc/udev/rules.d/99-away-mode-input.rules >/dev/null || true
    run_sudo udevadm control --reload-rules || true
    run_sudo udevadm trigger --subsystem-match=input || true
  fi
  if [ "${NEED_RAPL}" -eq 1 ]; then
    printf '%s\n' 'SUBSYSTEM=="powercap", KERNEL=="intel-rapl:0", RUN+="/bin/chmod a+r /sys/class/powercap/intel-rapl:0/energy_uj"' \
      | run_sudo tee /etc/udev/rules.d/99-away-mode-rapl.rules >/dev/null || true
    run_sudo udevadm control --reload-rules || true
    run_sudo chmod a+r /sys/class/powercap/intel-rapl:0/energy_uj || true
  fi
  if [ "${NEED_HWMON}" -eq 1 ]; then
    run_sudo usermod -aG input "${USER}" || true
    printf '%s\n' '# Allow members of the '\''input'\'' group to control hwmon PWM fan speeds' \
      'SUBSYSTEM=="hwmon", ACTION=="add|change", RUN+="/bin/sh -c '\''for f in /sys$devpath/pwm[0-9] /sys$devpath/pwm[0-9]_enable /sys$devpath/pwm[0-9][0-9] /sys$devpath/pwm[0-9][0-9]_enable; do [ -e \"$f\" ] && chgrp input \"$f\" && chmod 0660 \"$f\"; done'\''"' \
      | run_sudo tee /etc/udev/rules.d/99-away-mode-hwmon.rules >/dev/null || true
    run_sudo udevadm control --reload-rules || true
    run_sudo udevadm trigger --subsystem-match=hwmon || true
  fi
  if [ "${NEED_VKMS}" -eq 1 ]; then
    run_sudo modprobe vkms || true
    echo "vkms" | run_sudo tee /etc/modules-load.d/away-mode-vkms.conf >/dev/null || true
  fi
  if [ "${NEED_SYMLINK}" -eq 1 ]; then
    run_sudo ln -sf "${BIN_DIR}/away-mode" /usr/local/bin/away-mode || true
    run_sudo ln -sf "${BIN_DIR}/away-mode-mcp" /usr/local/bin/away-mode-mcp || true
  fi
fi

systemctl --user restart away-mode.service || true

echo ""
echo "away-mode installed and running! ($("${BIN_DIR}/away-mode" --version 2>/dev/null || echo 'rust binary'))"
echo "Check status : systemctl --user status away-mode.service"
echo "Pair device  : away-mode pair"
if [ "${FIRST_INSTALL}" -eq 1 ]; then
  echo ""
  echo "Generating initial pairing QR & code..."
  "${BIN_DIR}/away-mode" pair || true
fi
