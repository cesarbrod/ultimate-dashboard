# The Mother of All Dashboards — Specs

## 1. Core architecture
- Web-based dashboard served from a local server (localhost only).
- Runs as root (required for hardware metrics, process info, logs, NVRAM, SMART, etc.).
- **Two-tier polling**:
  - *Always-on health monitors* (conservative): a small set of required health items (e.g., load average, CPU/memory/disk pressure, critical alerts) poll in the background at a long, configurable interval so the dashboard itself is never a resource hog.
  - *On-demand panels*: all other panel data is lazy-loaded / polled only when the panel is visible or expanded; hidden panels poll at reduced interval or not at all.
- Backend exposes a JSON API; frontend consumes it and renders real-time updates.
- Transport: HTTP polling first (simple), with optional SSE/WebSocket later for push alerts.

## 2. UI / frontend
- Single-page dashboard, dark theme, responsive.
- Composed of **collapsible panels** (accordion), one per monitoring domain.
- **Panel requiring attention is shown immediately**: auto-expanded, highlighted (border/background flash), stays expanded until acknowledged or condition clears.
- Severity levels: `info` / `warning` / `critical`.
- **Sound alerts** for critical events (HTML5 Audio, configurable sound file, muted by default until first interaction).
- Each panel shows: current values, mini history/sparkline, threshold indicators, last-checked timestamp, refresh button.
- Global header: server hostname, uptime, load average, overall health status, mute/acknowledge-all controls, settings.

## 3. Monitoring modules (panels)

### CPU
- Grouped: aggregate user/system/iowait/idle/steal, load average (1/5/15 min), CPU count, frequency range.
- Per-CPU: usage %, temperature (coretemp), current frequency, top process per CPU.

### GPU (grouped and by GPU)
- Per-GPU: utilization %, memory used/total, temperature, power draw, fan speed, clock.
- Grouped: aggregate across GPUs.

### Memory
- Total/used/free/buffers/cache, swap used/total, available, page-in/page-out, OOM events.

### NVRAM
- NVRAM device health, temperature, spare capacity, media/unit errors, percentage used.

### Disk usage (grouped and by disk)
- Grouped: total capacity/used/free across mounts, aggregate I/O.
- Per-disk/partition: mount point, filesystem, size/used/avail/use%, inodes, read/write bytes/s, IOPS, await, SMART health & temperature.

### Network (by interface)
- Per-interface: bytes/packets in/out, errors, drops, carrier speed, duplex, active connections count, top talkers per interface.

### Processes & general resources
- Process list: PID, user, CPU%, memory%, state, command, runtime, nice, fd count.
- Top hoggers by CPU / memory / disk I/O.
- Zombie processes, high FD usage, load average, logged-in users, active sessions.

## 4. Alerts & security (auto-attention panels + sound)
- **Suspected accesses**: failed SSH logins, successful logins from unusual times/users, new sudo usage, new user accounts, root login attempts.
- **Hogging processes**: process exceeding CPU/memory/disk thresholds for sustained period.
- **Disk errors**: SMART reallocated/pending/offline uncorrectable sectors, I/O errors, filesystem read-only remounts.
- **Memory errors**: ECC/CE errors, OOM killer invocations, swap thrashing.
- On alert: panel auto-expands + highlights + sound plays + alert logged in an "Alerts" panel with timestamp/source/severity and acknowledge button.

## 5. Suggested additions (for future phases)
- Temperature sensors: CPU cores, GPU, NVMe, disk, motherboard (lm-sensors / hwmon).
- Battery & power status (if laptop/UPS): charge %, charging state, time remaining.
- Systemd services: failed services, services using most resources.
- Docker containers: running/stopped, CPU/memory/net per container.
- Kernel ring buffer (dmesg): recent errors/panics/warnings.
- Log tailing: auth.log, syslog, kern.log, nginx/apache access+error logs.
- Active user sessions: `who`, `w`, `last`, utmp/wtmp, TTY/pts sessions.
- Listening ports & established connections: `ss`/`netstat` per port/process.
- Pending package / security updates (apt/dnf/pacman).
- Swap usage & swap-ins/outs.
- Mount points & filesystem health (fsck state, read-only mounts).
- NTP / time sync status (chrony/systemd-timesyncd).
- Cron / at jobs scheduled soon.
- Open file descriptors / ulimits approaching limits.

## 6. Technical stack (suggested)
- Backend: Python + FastAPI (or Flask) running as root; `psutil` for CPU/mem/proc/net/disk; `pycuda`/`pynvml` or `nvidia-smi` parsing for GPU; `nvme`/`smartctl` parsing for NVRAM/disk; journalctl/log file reads for alerts.
- Frontend: vanilla HTML/CSS/JS (no build step) served by the backend, or a light framework if preferred later.
- Sound: `<audio>` element, user-configurable alert sound.
- Config: `config.yaml`/`config.json` for thresholds, ignored mounts/interfaces/processes, sound path, poll intervals.

## 7. Delivery phases (step by step)
1. **Skeleton local server + health/`/` endpoint + config file** (done)
2. **CPU panel (grouped + per-CPU)** (done) — `/api/cpu`
3. **Memory + swap panel** (done) — `/api/memory`
4. **Disk panel (grouped + per-disk + SMART)** (done) — `/api/disk`
5. **Network panel (by interface)** (done) — `/api/network`
6. **GPU panel (grouped + per-GPU)** (done) — `/api/gpu`
7. **Processes panel + top hoggers** (done) — `/api/processes`
8. **NVRAM panel** (done) — `/api/nvram`
9. **Alerts engine + sound + auto-expand attention panels** (done) — `/api/alerts`
10. **Security/suspected-access panel** (done) — `/api/security`
11. **Disk/memory error detection + alerts** (done) — `/api/errors`
12. **Suggested additions** (done) — `/api/sensors`, `/api/battery`, `/api/services`, `/api/docker`, `/api/logs`, `/api/sessions`, `/api/ports`, `/api/updates`, `/api/ntp`, `/api/cron`
13. **HTML/CSS/JS frontend dashboard (htop-style)** (done) — `/` serves `templates/dashboard.html` with 20 compact panels all visible at once with summarized info, progress bars, color-coded severity, sticky alert toasts (45s TTL), two-tier polling, sound alerts, auto-expand attention.