# Session Memory — ultimate-dashboard

Purpose: allow returning to an interrupted session at any time.

## Last session (this one)

- Created project root `/home/brod/scripts/opencode/ultimate-dashboard` (was empty).
- Wrote `todo.md` with full spec: local web server as root, two-tier polling
  (always-on conservative health monitors + on-demand panels), collapsible panels,
  auto-expand attention panels, sound alerts, all monitoring modules, alert
  categories, suggested additions, suggested stack, 12-phase delivery plan.
- Updated `todo.md` Core architecture: added two-tier polling so required health
  items are always monitored conservatively, while hidden panels poll rarely.
- Created `LICENSE` (GPLv3 or later).
- Created `README.md` with quick start, per-phase curl tests, and session-memory
  file descriptions.
- Created `SESSION.md` (this file) and `PROGRESS.md`.
- Created `config.json`, `requirements.txt`, `server.py` for Phase 1.
- Phase 1: skeleton local server + health endpoint + config — DONE.
  - `server.py`, `config.json`, `requirements.txt` created.
  - Endpoints verified: `/`, `/api/config`, `/api/health`, `/api/poll` all return JSON.
  - Server runs on http://127.0.0.1:5000 (localhost only).

- Phase 2: CPU panel — DONE.
  - Added `/api/cpu` endpoint returning grouped (cpu count, usage %, iowait, system, user, steal, frequency range, temperatures, load average) + per-CPU (usage %, frequency, temperature) + top_processes.
  - Helper functions: `cpu_temperatures()`, `top_processes()`.
  - Verified with curl returning valid JSON on 12-core/6-physical system.

- Phase 3: Memory + swap panel — DONE.
  - Added `/api/memory` endpoint returning virtual memory (total, available, used, free, active, inactive, buffers, cached, shared, percent) + swap (total, used, free, percent, sin, sout).
  - Helper function: `memory_swap()`.
  - Verified with curl returning valid JSON on system with ~33GB RAM, 21GB swap.

- Phase 4: Disk panel — DONE.
  - Added `/api/disk` endpoint returning grouped (total, used, free, percent, count) + per-disk (device, mountpoint, fstype, opts, total, used, free, percent, io counters, SMART best-effort via smartctl).
  - Helper functions: `disk_io_counters_map()`, `smartctl_device()`.
  - Verified with curl returning valid JSON on system with 5 mounts (nvme + sda/sdb).

- Phase 5: Network panel — DONE.
  - Added `/api/network` endpoint returning per-interface (bytes, packets, errors, drops, isup, duplex, speed, mtu, ipv4, ipv6, mac) + active_connections count.
  - Fixed address-family classification (psutil uses numeric families: 2=AF_INET, 10=AF_INET6, 17=AF_LINK).
  - Verified with curl returning enp4s0 + wlo1 with IPv4/IPv6/MAC.

- Phase 6: GPU panel — DONE (enhanced with fallbacks).
  - Added `/proc/driver/nvidia/gpus/` parsing as fallback when pynvml/nvidia-smi fail (driver/library version mismatch).
  - Added lspci parsing as last-resort GPU detection.
  - GPU now detected: NVIDIA GeForce GTX 1660 Ti (bus 0000:01:00.0, UUID GPU-f5963d80-...) via /proc/driver/nvidia.
  - Live metrics (util, temp, power, memory) unavailable on this host due to driver/library mismatch; static info shown instead.

- Phase 7: Processes panel — DONE.
  - Added `/api/processes` endpoint returning count, zombie_count, zombies (top 10), top_cpu/top_memory/top_io (top 10 each), and all processes.
  - Each process: pid, name, username, status, cpu_percent, memory_percent, memory_rss/vms, io_read/write_bytes, num_fds, nice, runtime_seconds, cmdline.
  - Helper function: `process_info()`.
  - Gracefully handles NoSuchProcess/AccessDenied/ZombieProcess per process.

- Phase 8: NVRAM panel — DONE.
  - Added `/api/nvram` endpoint returning grouped (count, any_critical_warning, max_temperature_c) + per-device (device_path, model, serial, firmware, capacity, temperature_c, spare_percent, used_percent, media_errors, num_err_log_entries, critical_warning, power_on_hours, unsafe_shutdowns, smart).
  - Uses nvme CLI (`nvme list -o json` + `nvme smart-log <dev> -o json`).
  - Gracefully returns `available: false` + reason when nvme CLI not found (this host).
  - Helper functions: `nvme_devices()`, `nvme_smart_log()`.

- Phase 9: Alerts engine — DONE.
  - Added in-memory alerts store (thread-safe, capped at 1000) with severity levels (info/warning/critical).
  - `evaluate_health_alerts()` generates alerts from health snapshot: CPU, memory, disk, load, temperature thresholds from config.json.
  - Endpoints: `/api/alerts` (list, filter by acked/severity/limit), `/api/alerts/acknowledge` (POST single), `/api/alerts/acknowledge-all` (POST all).
  - Integrated into `/api/health` (always-on monitor) so alerts are generated conservatively in background.
  - Sound config already in config.json (sound_enabled, sound_file, auto_expand_attention) — frontend will consume in UI phase.

- Phase 10: Security panel — DONE.
  - Added `/api/security` endpoint returning auth_events (failed/accepted logins, root logins, sudo usage parsed from /var/log/auth.log or /var/log/secure) + recent_users (UID >= 1000 from /etc/passwd).
  - Helper functions: `read_file_lines()`, `parse_auth_log()`, `_extract_syslog_timestamp()`, `recent_users()`.
  - Events sorted most-recent-first, capped at 100.

- Phase 11: Disk/memory error detection — DONE.
  - Added `/api/errors` endpoint returning disk I/O errors, FS read-only remounts, OOM killer invocations, memory ECC errors parsed from /var/log/kern.log, /var/log/syslog, /var/log/dmesg.
  - Error events also raise alerts in the in-memory store (surfacing in /api/alerts).
  - Integrated error detection into /api/health (always-on monitor).
  - Helper functions: `parse_kernel_log_errors()`.
  - Gracefully returns empty when no kernel logs exist or no errors found.

- Phase 13: HTML/CSS/JS frontend dashboard — DONE (htop-style rewrite).
  - Rewrote `templates/dashboard.html` as a dense htop-inspired dashboard:
    * All 20 panels visible at once in compact summarized form (no collapsing needed).
    * Each panel shows key metrics with color-coded severity chips and CSS progress bars.
    * Monospace font (JetBrains Mono) for data values; dark theme (BrodTec palette).
    * Sticky alert toasts (top-right) persist for 45s (TOAST_TTL_MS), dismissible individually or all-at-once.
    * Header health pill reflects worst severity across panels + alerts.
    * Two-tier polling: always-on health (12s) + on-demand panels (4s visible / 60s hidden).
    * Sound alerts for critical events (HTML5 Audio, muted by default).
    * Per-panel expand toggle to show detail view; panels auto-highlight on warning/critical.
  - UI patterns borrowed from linkedin_articles: BrodTec orange `#e55925` palette, Work Sans/Space Grotesk/JetBrains Mono fonts.
  - Changed `/` route to render `dashboard.html`; `/api/health` remains the JSON health endpoint.
  - Frontend fetches `/api/config` on init for sound/threshold settings.
  - All 22 API endpoints verified returning HTTP 200.

## Where to resume

All 13 phases complete. The dashboard is fully functional at http://localhost:5000.
Next steps could be: SSE/WebSocket for push alerts, persistent alert storage, config UI, themes, PDF/CSV export, mobile tweaks.

## Where to resume

All 13 phases complete. The dashboard is fully functional at http://localhost:5000.
Next steps could be: SSE/WebSocket for push alerts, persistent alert storage, config UI, themes, PDF/CSV export, mobile tweaks.

## Key conventions

- Backend: Python + Flask, run as root, JSON API.
- Frontend: vanilla HTML/CSS/JS (no build step) served by the backend.
- Config: `config.json` (thresholds, poll intervals, sound path, ignored items).
- Memory files: `SESSION.md`, `PROGRESS.md`, `todo.md`.
- Test every phase with curl against `http://localhost:5000`.
