# Away Mode Performance Benchmarks (Python vs Rust)

Measured on **Ubuntu 26.04.1 LTS** (`junhee-B650M-K`, AMD Ryzen + AMD Radeon RX 6600, GNOME Wayland).

---

## 1. Python Baseline (`v0.1` — `python3 -m away_mode.cli`)

| Metric | Measured Value | Notes |
| --- | --- | --- |
| **Daemon RSS (`ps`)** | **46,980 KB (~45.9 MB)** | `VSZ: 730,212 KB`, `NLWP: 10` threads |
| **systemd `MemoryCurrent` / `Peak`** | **26.2 MiB / 46.9 MiB** | `27,471,872 B` current / `49,143,808 B` peak |
| **Daemon Long-Run CPU (`01:53:17`)** | **60.33 s (~0.89% avg)** | Driven by spawning `/usr/bin/powerprofilesctl` every 10s |
| **Idle 10.5s CPU Delta** | **90.3 ms (0.86%)** | Measured over 10.51s wall time |
| **CLI `--help` Cold Start (5 runs)** | **60.8 ms avg** | `59.8 – 63.5 ms` |
| **CLI `status` Latency (5 runs)** | **131.5 ms avg** | `117.6 – 139.0 ms` (Unix socket roundtrip + Python startup) |
| **HTTP `GET /status` Latency (5 runs)** | **76.7 ms avg** | `75.1 – 81.6 ms` (includes subprocess `powerprofilesctl get`) |
| **Disk Footprint** | **684 KB** (`src/away_mode`) / **4.7 MB** (`~/.local/share/away-mode`) | Plus system Python 3.14, `python3-evdev`, `PyGObject`, `GTK 3.0` |

---

## 2. Rust Native vs Python Baseline

| Metric | Python Baseline | Rust Native (`release`) | Improvement |
| --- | --- | --- | --- |
| **Binary / Install Size** | 684 KB src + Python/GTK/GI runtime | 5.25 MiB (5,502,800 bytes single binary, bundled SQLite/TLS/D-Bus) | Single standalone executable (no Python/GTK runtime) |
| **Daemon RSS** | ~45.9 MB (systemd 26.2 MiB) | 7.93 MiB (`VmRSS` 8,116 KB, `VmHWM` 8,116 KB) | **5.8x lower** (-82.7%) |
| **Idle 10.5s CPU Delta** | 90.3 ms (0.86%) | 10.00 ms (0.095%) | **9.0x lower** (-88.9%) |
| **CLI `--help` Cold Start** | 60.8 ms | 1.38 ms | **44.1x faster** |
| **CLI `status` Latency** | 131.5 ms | 2.57 ms | **51.2x faster** |
| **HTTP `GET /status` Latency** | 76.7 ms | 0.91 ms | **84.3x faster** |

### Rust Benchmark Raw Notes (`rust/target/release/away-mode`)
- Build profile: `opt-level = "z"`, `lto = true`, `codegen-units = 1`, `strip = true`, `panic = "abort"` (`rustc 1.100.1`).
- Measured with `display.backend = "mock"`, `failsafe.enabled = true`, `relay.url = ""`, `PowerManager` active (D-Bus `org.freedesktop.UPower.PowerProfiles`, RAPL, hwmon, SQLite), HTTP `127.0.0.1:18765`, Unix socket.
- `away-mode --help` (5 runs, ms): `[1.70, 1.41, 1.28, 1.28, 1.22]` -> avg `1.38 ms`
- `away-mode status` via Unix socket (5 runs, ms): `[3.24, 2.64, 2.21, 2.26, 2.49]` -> avg `2.57 ms`
- `GET /status` HTTP loopback (5 runs, ms): `[0.94, 0.95, 0.71, 1.25, 0.69]` -> avg `0.91 ms`
- Process stats (`/proc/<pid>/status`): `VmRSS: 8116 kB`, `VmHWM: 8116 kB`, `VmSize: 956084 kB`, `Threads: 15`
- Idle CPU delta (`/proc/<pid>/stat` utime+stime): `10.00 ms over 10.50s (0.095%)`
