# Tutorial — ultimate-dashboard

Step-by-step guide to installing, running, and using the ultimate-dashboard on a regular Linux machine. No prior experience with Flask or web development is required.

## What this is

ultimate-dashboard is a local system-monitoring tool. You run a small Python web server on the computer you want to watch, then open `http://127.0.0.1:5000` in a browser on that same machine to see CPU, memory, disk, network, GPU, processes, sensors, security events, and more.

All data stays on your computer. Nothing is uploaded to the internet.

## Prerequisites

You need:

- A Linux computer (Ubuntu, Debian, Fedora, Arch, Mint, etc.)
- Python 3.8 or newer (`python3 --version`)
- `pip` (usually installed with Python)
- Root/sudo access (the server needs it to read hardware and system metrics)

Check Python:

```bash
python3 --version
```

If you don't have `pip`, install it first (example for Ubuntu/Debian):

```bash
sudo apt update
sudo apt install python3-pip python3-venv
```

## Step 1 — Get the project

```bash
git clone https://github.com/cesarbrod/ultimate-dashboard.git
cd ultimate-dashboard
```

If you don't have git, download the ZIP from GitHub and unpack it, then `cd` into the folder.

## Step 2 — Create a virtual environment (recommended)

This keeps the dashboard's Python packages separate from your system Python.

```bash
python3 -m venv .venv
source .venv/bin/activate
```

You'll see `(.venv)` appear at the start of your terminal prompt. To leave the virtual environment later, run `deactivate`.

## Step 3 — Install dependencies

```bash
pip install -r requirements.txt
```

This installs Flask and psutil, the only two Python packages the dashboard needs.

## Step 4 — Run the server

The dashboard must run as root so it can read temperatures, disk SMART data, process lists, logs, etc.

```bash
sudo python3 server.py
```

You should see output like:

```
 * Running on http://127.0.0.1:5000
Press CTRL+C to quit
```

Leave this terminal open while you use the dashboard. To stop the server, press `Ctrl+C`.

## Step 5 — Open the dashboard

Open your web browser and go to:

```
http://127.0.0.1:5000
```

You'll see a dark-themed page with a header at the top and many panels below it.

## Using the dashboard

### Header (top bar)

- **System Health pill** (top-left): shows the overall status (OK / warning / critical), CPU load, and uptime.
- **Speaker button**: mutes or unmutes the critical-alert beep. The dashboard starts muted.
- **"Ack all alerts" button**: acknowledges every active alert at once.

### Panels

Each panel is one system area (CPU, Memory, Disk, etc.).

- **Collapsed view**: shows 4 summary lines with color-coded values (green = OK, yellow = warning, red = critical).
- **Expand**: click a panel's header or its arrow button to see more detail. Click again to collapse.
- **Auto-expand**: if a panel reaches warning or critical, it expands and highlights itself automatically.

### Alert toasts

When something goes wrong, a small toast appears in the top-right corner:

- Click the toast to open a detail window with the full information (source, severity, message, time, and any extra fields).
- Click **"dismiss"** on a toast to remove it without acknowledging the underlying alert.
- Click **"Acknowledge"** inside the detail window to mark the alert as handled on the server.
- Toasts disappear automatically after 45 seconds.

## Configuration

Edit `config.json` in a text editor to change behavior:

```json
{
  "server": { "host": "127.0.0.1", "port": 5000, "debug": false },
  "polling": {
    "always_on_interval_seconds": 15,
    "on_demand_visible_interval_seconds": 5,
    "on_demand_hidden_interval_seconds": 60
  },
  "thresholds": {
    "cpu_percent_critical": 90,
    "cpu_percent_warning": 75,
    "memory_percent_critical": 90,
    "memory_percent_warning": 75,
    "disk_percent_critical": 90,
    "disk_percent_warning": 75,
    "load_per_cpu_critical": 4.0,
    "load_per_cpu_warning": 2.0,
    "temperature_critical_c": 85,
    "temperature_warning_c": 70
  },
  "alerts": {
    "sound_enabled": false,
    "sound_file": "/usr/share/sounds/alsa/Front_Center.wav",
    "auto_expand_attention": true
  },
  "ignored": {
    "mounts": ["/proc", "/sys", "/dev", "/run", "/boot/efi"],
    "filesystems": ["proc", "sysfs", "devtmpfs", "tmpfs"],
    "interfaces": ["lo"],
    "process_names": []
  }
}
```

Common changes:

- **Enable the alert beep**: set `"sound_enabled": true` and make sure `sound_file` points to a WAV file that exists on your system.
- **Change thresholds**: lower `cpu_percent_warning` from 75 to 60 if you want to be warned earlier about high CPU.
- **Change the port**: set `"port"` to something other than 5000 if port 5000 is already in use.

Save the file and restart the server (`Ctrl+C`, then `sudo python3 server.py`) for changes to take effect.

## Checking metrics with curl (optional)

Every panel has a JSON API endpoint. From a terminal you can run:

```bash
curl http://localhost:5000/api/health
curl http://localhost:5000/api/cpu
curl http://localhost:5000/api/memory
curl http://localhost:5000/api/disk
curl http://localhost:5000/api/network
curl http://localhost:5000/api/alerts?acknowledged=false
```

To acknowledge one alert by ID:

```bash
curl -X POST http://localhost:5000/api/alerts/acknowledge -H 'Content-Type: application/json' -d '{"id": 42}'
```

## Stopping and restarting

- Stop: `Ctrl+C` in the server terminal.
- Restart: `sudo python3 server.py` again.
- After editing `config.json`: restart the server.

## Troubleshooting

| Problem | Likely cause | Fix |
|---------|--------------|-----|
| `Command 'python3' not found` | Python not installed | Install python3 via your distro's package manager |
| `ModuleNotFoundError: No module named 'flask'` | Dependencies not installed | Run `pip install -r requirements.txt` |
| `OSError: [Errno 98] Address already in use` | Port 5000 taken | Change `"port"` in config.json and restart |
| Page won't load | Server not running or wrong URL | Make sure `sudo python3 server.py` is running; visit `http://127.0.0.1:5000` |
| Missing temperatures / GPU info | Drivers or tools not installed | Some panels show "unavailable" when the underlying tool (nvidia-smi, nvme, smartctl, sensors) isn't present — this is normal |
| Permission errors reading logs | Not running as root | Run with `sudo python3 server.py` |

## Where the code lives

- `server.py` — the Flask backend and all `/api/*` endpoints
- `templates/dashboard.html` — the browser page (HTML/CSS/JavaScript, no build step)
- `config.json` — settings you can edit
- `requirements.txt` — Python packages needed
- `LICENSE` — GPLv3 or later

## License

GPLv3 or later. See [`LICENSE`](LICENSE).
