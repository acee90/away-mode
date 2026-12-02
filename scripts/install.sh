#!/usr/bin/env bash
set -euo pipefail

for arg in "$@"; do
  case "${arg}" in
    -h|--help)
      cat <<'HELP'
Usage: install.sh [OPTIONS]

Install or update away-mode on Ubuntu Desktop.

Options:
  -h, --help        Show this help message and exit
  --uninstall       Uninstall away-mode (use --purge to also remove config)
  --purge           Used with --uninstall to remove ~/.config/away-mode and udev rule

Environment variables:
  AWAY_MODE_RELAY_URL   Pre-configure [relay] url in config.toml
  AWAY_MODE_REPO_URL    Override git repository URL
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

REPO_URL="${AWAY_MODE_REPO_URL:-https://github.com/acee90/away-mode.git}"
INSTALL_BASE="${HOME}/.local/share/away-mode"
BIN_DIR="${HOME}/.local/bin"
SYSTEMD_USER_DIR="${HOME}/.config/systemd/user"
APP_DIR="${HOME}/.local/share/applications"
CONFIG_PATH="${HOME}/.config/away-mode/config.toml"

# Detect whether running from a local git checkout or piped via curl | bash
SCRIPT_DIR=""
if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then
  CANDIDATE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  if [ -f "${CANDIDATE}/pyproject.toml" ]; then
    SCRIPT_DIR="${CANDIDATE}"
  fi
fi

if [ -n "${SCRIPT_DIR}" ]; then
  REPO_DIR="${SCRIPT_DIR}"
  echo "[1/6] Using local repository at ${REPO_DIR}"
else
  REPO_DIR="${INSTALL_BASE}/repo"
  echo "[1/6] Fetching away-mode from ${REPO_URL}..."
  mkdir -p "${INSTALL_BASE}"
  if ! command -v git >/dev/null 2>&1; then
    echo "Error: git is required. Install with: sudo apt-get install -y git" >&2
    exit 1
  fi
  if [ -d "${REPO_DIR}/.git" ]; then
    git -C "${REPO_DIR}" fetch --depth 1 origin main
    git -C "${REPO_DIR}" reset --hard FETCH_HEAD
  else
    rm -rf "${REPO_DIR}"
    git clone --depth 1 "${REPO_URL}" "${REPO_DIR}"
  fi
fi

echo "[2/6] Installing away-mode launchers into ${BIN_DIR}..."
mkdir -p "${BIN_DIR}"

# Prefer uv/pip if evdev is not in system python3, otherwise zero-venv direct wrapper
PYTHON_BIN="python3"
if ! python3 -c "import evdev" >/dev/null 2>&1; then
  if command -v uv >/dev/null 2>&1; then
    VENV_DIR="${INSTALL_BASE}/venv"
    uv venv --system-site-packages "${VENV_DIR}" >/dev/null
    uv pip install --python "${VENV_DIR}/bin/python" -e "${REPO_DIR}" >/dev/null
    PYTHON_BIN="${VENV_DIR}/bin/python"
  elif python3 -m pip --version >/dev/null 2>&1; then
    python3 -m pip install --user --break-system-packages -e "${REPO_DIR}" >/dev/null 2>&1 \
      || python3 -m pip install --user -e "${REPO_DIR}" >/dev/null
  else
    echo "NOTE: 'python3-evdev' is not installed; physical mouse/keyboard failsafe needs it."
    echo "      Install with: sudo apt-get install -y python3-evdev"
  fi
fi

cat > "${BIN_DIR}/away-mode" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}/src\${PYTHONPATH:+:\$PYTHONPATH}"
exec "${PYTHON_BIN}" -m away_mode.cli "\$@"
EOF
chmod +x "${BIN_DIR}/away-mode"

cat > "${BIN_DIR}/away-mode-mcp" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${REPO_DIR}/src\${PYTHONPATH:+:\$PYTHONPATH}"
exec "${PYTHON_BIN}" -m away_mode.mcp_server "\$@"
EOF
chmod +x "${BIN_DIR}/away-mode-mcp"

echo "[3/6] Initializing configuration..."
FIRST_INSTALL=0
if [ ! -f "${CONFIG_PATH}" ]; then
  FIRST_INSTALL=1
fi
"${BIN_DIR}/away-mode" init-config
if [ -n "${AWAY_MODE_RELAY_URL:-}" ] && [ -f "${CONFIG_PATH}" ]; then
  python3 - "${CONFIG_PATH}" "${AWAY_MODE_RELAY_URL}" <<'PYEOF'
import sys
from pathlib import Path

cfg_path = Path(sys.argv[1])
relay_url = sys.argv[2].strip()
text = cfg_path.read_text(encoding="utf-8")
if "[relay]" in text:
    lines = text.splitlines()
    out = []
    in_relay = False
    replaced = False
    for line in lines:
        if line.strip().startswith("["):
            in_relay = line.strip() == "[relay]"
        if in_relay and line.strip().startswith("url"):
            out.append(f'url = "{relay_url}"')
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f'url = "{relay_url}"')
    cfg_path.write_text("\n".join(out) + "\n", encoding="utf-8")
else:
    cfg_path.write_text(text.rstrip() + f'\n\n[relay]\nurl = "{relay_url}"\n', encoding="utf-8")
PYEOF
  echo "Configured relay URL: ${AWAY_MODE_RELAY_URL}"
fi

echo "[4/6] Installing systemd --user service..."
mkdir -p "${SYSTEMD_USER_DIR}"
cp "${REPO_DIR}/systemd/away-mode.service" "${SYSTEMD_USER_DIR}/away-mode.service"
systemctl --user daemon-reload
systemctl --user enable --now away-mode.service

echo "[5/6] Installing desktop application entry..."
mkdir -p "${APP_DIR}"
sed "s|^Exec=.*|Exec=${BIN_DIR}/away-mode gui|" "${REPO_DIR}/desktop/away-mode.desktop" > "${APP_DIR}/away-mode.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${APP_DIR}" || true

if [ ! -e /usr/local/bin/away-mode ] && [ -w /usr/local/bin ]; then
  ln -sf "${BIN_DIR}/away-mode" /usr/local/bin/away-mode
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

if [ "${NEED_INPUT}" -eq 1 ] || [ "${NEED_SYMLINK}" -eq 1 ] || [ "${NEED_VKMS}" -eq 1 ] || [ "${NEED_RAPL}" -eq 1 ]; then
  if [ "${NEED_INPUT}" -eq 1 ]; then
    run_sudo usermod -aG input "${USER}" || true
    run_sudo cp "${REPO_DIR}/systemd/99-away-mode-input.rules" /etc/udev/rules.d/99-away-mode-input.rules || true
    run_sudo udevadm control --reload-rules || true
    run_sudo udevadm trigger --subsystem-match=input || true
  fi
  if [ "${NEED_RAPL}" -eq 1 ]; then
    run_sudo cp "${REPO_DIR}/systemd/99-away-mode-rapl.rules" /etc/udev/rules.d/99-away-mode-rapl.rules || true
    run_sudo udevadm control --reload-rules || true
    run_sudo chmod a+r /sys/class/powercap/intel-rapl:0/energy_uj || true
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
echo "away-mode installed and running!"
echo "Check status : systemctl --user status away-mode.service"
echo "Pair device  : away-mode pair"
if [ "${FIRST_INSTALL}" -eq 1 ]; then
  echo ""
  echo "Generating initial pairing QR & code..."
  "${BIN_DIR}/away-mode" pair || true
fi
