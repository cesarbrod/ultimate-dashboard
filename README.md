# ultimate-dashboard

A local, web-based system dashboard for Linux. It runs a small Python + Flask server on your machine (localhost only) and displays CPU, memory, disk, network, GPU, NVRAM, processes, sensors, services, security events, and more — all from your browser.

Designed to be run as root on the machine you want to monitor. Nothing is sent to the internet; all data stays on localhost.

```
http://127.0.0.1:5000
```

![ultimate-dashboard screenshot](screenshot/ud.png)

## Features

- **20 compact panels** visible at once on one page (System Health, CPU, Memory, Disk, Network, GPU, NVRAM, Processes, Security, Errors, Sensors, Battery, Services, Docker, Logs, Sessions, Ports, Updates, NTP, Cron)
- **Color-coded severity** (OK / warning / critical) with progress bars on every panel
- **Collapsible panels**: click a panel header to expand and see more detail; collapse to return to the 4-line summary
- **Auto-expand**: panels that hit warning/critical thresholds expand themselves and highlight
- **Alert toasts**: warning/critical events pop up in the top-right; click a toast to see full details and acknowledge it
- **Sound alerts**: optional beep on critical events (muted by default; toggle with the speaker button in the header)
- **Two-tier polling**: the health monitor always runs in the background; individual panels only fetch data when expanded, saving resources
- **JSON API**: every panel has a corresponding `/api/*` endpoint you can query with `curl`

## Requirements

- Linux
- Python 3.8+
- `pip` (to install Flask and psutil)

No Node.js, npm, Docker, or build step required. The frontend is plain HTML/CSS/JS served directly by the Python backend.

## Install

```bash
# 1. Get the project
git clone https://github.com/cesarbrod/ultimate-dashboard.git
cd ultimate-dashboard

# 2. (Recommended) create a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install Python dependencies
pip install -r requirements.txt
```

## Run

The server must run as **root** so it can read hardware metrics, process info, logs, NVRAM, etc.

```bash
sudo python3 server.py
```

Then open your browser to:

```
http://127.0.0.1:5000
```

The server binds to `127.0.0.1` only (localhost), so it is not reachable from other machines on your network.

To stop the server, press `Ctrl+C` in the terminal where it runs.

## Using the dashboard

| What you want | How |
|---------------|-----|
| See overall system state | Look at the **System Health** pill in the top-left header |
| Mute/unmute alert sound | Click the speaker button in the header |
| Acknowledge all alerts | Click **"Ack all alerts"** in the header |
| View a panel in detail | Click that panel's header to expand it |
| Collapse a panel again | Click the header / arrow button once more |
| See warning/critical panels | They auto-expand and highlight themselves |
| See alert details | Click any toast in the top-right corner |
| Dismiss a toast | Click **"dismiss"** on the toast |
| Check a specific metric | Use the `/api/*` endpoints (see below) |

Panels show a 4-line summary when collapsed. Expand a panel to see extra detail (for example, the Processes panel adds top I/O when expanded).

## Configuration

Edit `config.json` to change thresholds, polling intervals, sound, and ignored items:

- `server.host` / `server.port` — address and port the server listens on (default `127.0.0.1:5000`)
- `polling.*` — how often the health monitor and panels refresh
- `thresholds.*` — CPU/memory/disk/load/temperature values that trigger warning/critical
- `alerts.sound_enabled` — set to `true` to enable the alert beep
- `alerts.sound_file` — path to a WAV file played on critical alerts
- `alerts.auto_expand_attention` — whether problem panels auto-expand
- `ignored.*` — mounts, filesystems, interfaces, and process names to skip

## JSON API (curl examples)

Every panel is also available as a JSON endpoint:

```bash
curl http://localhost:5000/api/config
curl http://localhost:5000/api/health
curl http://localhost:5000/api/cpu
curl http://localhost:5000/api/memory
curl http://localhost:5000/api/disk
curl http://localhost:5000/api/network
curl http://localhost:5000/api/gpu
curl http://localhost:5000/api/processes
curl http://localhost:5000/api/nvram
curl http://localhost:5000/api/security
curl http://localhost:5000/api/errors
curl http://localhost:5000/api/sensors
curl http://localhost:5000/api/battery
curl http://localhost:5000/api/services
curl http://localhost:5000/api/docker
curl http://localhost:5000/api/logs
curl http://localhost:5000/api/sessions
curl http://localhost:5000/api/ports
curl http://localhost:5000/api/updates
curl http://localhost:5000/api/ntp
curl http://localhost:5000/api/cron
```

Alerts:

```bash
# List unacknowledged alerts
curl http://localhost:5000/api/alerts?acknowledged=false

# Acknowledge one alert (replace N with the alert id)
curl -X POST http://localhost:5000/api/alerts/acknowledge -H 'Content-Type: application/json' -d '{"id": N}'

# Acknowledge all alerts
curl -X POST http://localhost:5000/api/alerts/acknowledge-all -H 'Content-Type: application/json' -d '{}'
```

## Files

| File | Purpose |
|------|---------|
| `server.py` | Python + Flask backend and JSON API |
| `templates/dashboard.html` | The browser dashboard (HTML/CSS/JS) |
| `config.json` | Thresholds, polling, sound, and ignore settings |
| `requirements.txt` | Python dependencies (Flask, psutil) |
| `SESSION.md` | Session memory (what was done, what's next) |
| `PROGRESS.md` | Per-phase completion checklist |
| `todo.md` | Full specification and delivery plan |
| `LICENSE` | GPLv3 or later |

## License

GPLv3 or later. See [`LICENSE`](LICENSE).
