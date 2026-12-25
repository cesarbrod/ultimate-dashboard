#!/usr/bin/env python3
"""ultimate-dashboard — Phase 1: skeleton local server + health endpoint + config.

Run as root (required for hardware metrics, process info, logs, NVRAM, etc.).
Serves a JSON API on http://127.0.0.1:5000 (localhost only).
"""

import json
import os
import threading
import time
from datetime import datetime, timezone

import psutil
from flask import Flask, jsonify, request, render_template

APP = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
VERSION = "1.0.0-phase1"

START_TIME = time.time()


def load_config():
    """Load config.json, returning defaults if missing."""
    defaults = {
        "version": "1.0.0",
        "server": {"host": "127.0.0.1", "port": 5000, "debug": False},
        "polling": {
            "always_on_interval_seconds": 15,
            "on_demand_visible_interval_seconds": 5,
            "on_demand_hidden_interval_seconds": 60,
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
            "temperature_warning_c": 70,
        },
        "alerts": {
            "sound_enabled": False,
            "sound_file": "/usr/share/sounds/alsa/Front_Center.wav",
            "auto_expand_attention": True,
        },
        "ignored": {
            "mounts": ["/proc", "/sys", "/dev", "/run", "/boot/efi"],
            "filesystems": ["proc", "sysfs", "devtmpfs", "tmpfs"],
            "interfaces": ["lo"],
            "process_names": [],
        },
        "health": {
            "always_on_items": [
                "load_average",
                "cpu_pressure",
                "memory_pressure",
                "disk_pressure",
                "critical_alerts",
            ]
        },
    }
    if not os.path.exists(CONFIG_PATH):
        return defaults
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return defaults


CONFIG = load_config()


def boot_time():
    try:
        return datetime.fromtimestamp(psutil.boot_time(), tz=timezone.utc).isoformat()
    except Exception:  # pragma: no cover - defensive
        return None


def uptime_seconds():
    return time.time() - psutil.boot_time()


def load_average():
    try:
        return list(os.getloadavg())
    except OSError:  # pragma: no cover - non-Unix
        return [0.0, 0.0, 0.0]


def cpu_count():
    return psutil.cpu_count(logical=True) or 1


def cpu_percent():
    return psutil.cpu_percent(interval=None)


def memory_percent():
    return psutil.virtual_memory().percent


def disk_pressure_percent():
    """Worst disk usage % across non-ignored mounts (conservative, cheap check)."""
    ignored_mounts = set(CONFIG.get("ignored", {}).get("mounts", []))
    ignored_fs = set(CONFIG.get("ignored", {}).get("filesystems", []))
    worst = 0.0
    for part in psutil.disk_partitions(all=False):
        if part.mountpoint in ignored_mounts:
            continue
        if part.fstype in ignored_fs:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
            worst = max(worst, usage.percent)
        except OSError:
            continue
    return worst


def health_status(cpu_pct, mem_pct, disk_pct, load1, load_per_cpu):
    """Overall status: ok / warning / critical."""
    thresholds = CONFIG.get("thresholds", {})
    crit_cpu = thresholds.get("cpu_percent_critical", 90)
    warn_cpu = thresholds.get("cpu_percent_warning", 75)
    crit_mem = thresholds.get("memory_percent_critical", 90)
    warn_mem = thresholds.get("memory_percent_warning", 75)
    crit_disk = thresholds.get("disk_percent_critical", 90)
    warn_disk = thresholds.get("disk_percent_warning", 75)
    crit_load = thresholds.get("load_per_cpu_critical", 4.0)
    warn_load = thresholds.get("load_per_cpu_warning", 2.0)

    critical = (
        cpu_pct >= crit_cpu
        or mem_pct >= crit_mem
        or disk_pct >= crit_disk
        or load_per_cpu >= crit_load
    )
    warning = (
        cpu_pct >= warn_cpu
        or mem_pct >= warn_mem
        or disk_pct >= warn_disk
        or load_per_cpu >= warn_load
    )
    if critical:
        return "critical"
    if warning:
        return "warning"
    return "ok"


@APP.route("/", methods=["GET"])
def index():
    """Serve the dashboard HTML frontend."""
    return render_template("dashboard.html")


@APP.route("/api/config", methods=["GET"])
def api_config():
    """Return the current configuration."""
    return jsonify(CONFIG)


@APP.route("/api/health", methods=["GET"])
def api_health():
    """Always-on conservative health monitor endpoint."""
    load1, load5, load15 = load_average()
    cpu_pct = cpu_percent()
    mem_pct = memory_percent()
    disk_pct = disk_pressure_percent()
    load_per_cpu = load1 / cpu_count()

    health = {
        "status": health_status(cpu_pct, mem_pct, disk_pct, load1, load_per_cpu),
        "hostname": os.uname().nodename if hasattr(os, "uname") else "unknown",
        "uptime_seconds": round(uptime_seconds(), 2),
        "load_average": {"1min": load1, "5min": load5, "15min": load15},
        "cpu_percent": cpu_pct,
        "memory_percent": mem_pct,
        "disk_pressure_percent": disk_pct,
        "load_per_cpu": round(load_per_cpu, 2),
        "temperatures": cpu_temperatures(),
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
    }

    # Evaluate alerts from this health snapshot (best effort)
    try:
        evaluate_health_alerts(health)
    except Exception:  # pragma: no cover - defensive
        pass

    # Evaluate disk/memory errors from kernel logs (best effort)
    try:
        _err_events = parse_kernel_log_errors()
        for ev in _err_events:
            add_alert(
                source=ev["type"],
                severity=ev["severity"],
                message=ev["message"],
                details={
                    "raw": ev["raw"],
                    "source": ev["source"],
                    "timestamp": ev["timestamp"],
                },
            )
    except Exception:  # pragma: no cover - defensive
        pass

    return jsonify(health)


@APP.route("/api/poll", methods=["POST"])
def api_poll():
    """Client-driven on-demand poll hint. Body may include {'panel': 'cpu'} etc.

    Phase 1: acknowledges the request and returns current health. Real per-panel
    endpoints are added in later phases.
    """
    data = request.get_json(silent=True) or {}
    panel = data.get("panel")
    return jsonify(
        {
            "acknowledged": True,
            "panel": panel,
            "health": api_health().get_json(),
        }
    )


def cpu_temperatures():
    """Return CPU core temperatures in Celsius, best effort."""
    temps = []
    try:
        sensors = psutil.sensors_temperatures() or {}
    except Exception:  # pragma: no cover - defensive
        sensors = {}
    for label in ("coretemp", "cpu_thermal", "k10temp", "acpitz"):
        entries = sensors.get(label, [])
        for entry in entries:
            name = (entry.label or "").lower()
            if any(key in name for key in ("core", "cpu", "package", "tdie", "tctl")):
                if entry.current is not None:
                    temps.append(
                        {
                            "label": entry.label or label,
                            "current": round(entry.current, 1),
                            "high": round(entry.high, 1)
                            if entry.high is not None
                            else None,
                            "critical": round(entry.critical, 1)
                            if entry.critical is not None
                            else None,
                        }
                    )
    if not temps:
        # Fallback: any temperature sensor
        for label, entries in sensors.items():
            for entry in entries:
                if entry.current is not None:
                    temps.append(
                        {
                            "label": entry.label or label,
                            "current": round(entry.current, 1),
                            "high": round(entry.high, 1)
                            if entry.high is not None
                            else None,
                            "critical": round(entry.critical, 1)
                            if entry.critical is not None
                            else None,
                        }
                    )
    return temps


def top_processes(limit=5):
    """Return top processes by CPU percent, best effort."""
    procs = []
    for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent"]):
        try:
            info = proc.info
            if info.get("cpu_percent") is not None:
                procs.append(info)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    procs.sort(key=lambda p: p.get("cpu_percent", 0) or 0, reverse=True)
    return procs[:limit]


@APP.route("/api/cpu", methods=["GET"])
def api_cpu():
    """CPU panel: grouped + per-CPU metrics."""
    percpu_times = psutil.cpu_times_percent(interval=None, percpu=True)
    overall_times = psutil.cpu_times_percent(interval=None, percpu=False)
    cpu_count_logical = psutil.cpu_count(logical=True) or 1
    cpu_count_physical = psutil.cpu_count(logical=False) or 1

    freqs = []
    try:
        freq_list = psutil.cpu_freq(percpu=True) or []
        for f in freq_list:
            freqs.append(
                {
                    "current": round(f.current, 1) if f.current else None,
                    "min": round(f.min, 1) if f.min else None,
                    "max": round(f.max, 1) if f.max else None,
                }
            )
    except Exception:  # pragma: no cover - defensive
        freq_list = []

    # Temperature map keyed by core index best-effort
    temps = cpu_temperatures()

    per_cpu = []
    for i, ct in enumerate(percpu_times):
        entry = {
            "cpu": i,
            "user": round(ct.user, 1),
            "system": round(ct.system, 1),
            "iowait": round(getattr(ct, "iowait", 0), 1),
            "idle": round(ct.idle, 1),
            "steal": round(getattr(ct, "steal", 0), 1),
            "usage_percent": round(
                100 - ct.idle, 1
            ),
        }
        if i < len(freqs):
            entry["frequency"] = freqs[i]
        if i < len(temps):
            entry["temperature"] = temps[i]
        per_cpu.append(entry)

    # Grouped frequency range
    current_freqs = [f["current"] for f in freqs if f["current"] is not None]
    freq_range = None
    if current_freqs:
        freq_range = {
            "min": round(min(current_freqs), 1),
            "max": round(max(current_freqs), 1),
            "current_avg": round(sum(current_freqs) / len(current_freqs), 1),
        }

    grouped = {
        "cpu_count_logical": cpu_count_logical,
        "cpu_count_physical": cpu_count_physical,
        "user": round(overall_times.user, 1),
        "system": round(overall_times.system, 1),
        "iowait": round(getattr(overall_times, "iowait", 0), 1),
        "idle": round(overall_times.idle, 1),
        "steal": round(getattr(overall_times, "steal", 0), 1),
        "usage_percent": round(100 - overall_times.idle, 1),
        "frequency_range": freq_range,
        "temperatures": temps,
        "load_average": {"1min": load_average()[0], "5min": load_average()[1], "15min": load_average()[2]},
    }

    return jsonify(
        {
            "grouped": grouped,
            "per_cpu": per_cpu,
            "top_processes": top_processes(),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def memory_swap():
    """Return memory + swap metrics."""
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    return {
        "virtual": {
            "total": vm.total,
            "available": vm.available,
            "used": vm.used,
            "free": vm.free,
            "active": getattr(vm, "active", None),
            "inactive": getattr(vm, "inactive", None),
            "buffers": getattr(vm, "buffers", None),
            "cached": getattr(vm, "cached", None),
            "shared": getattr(vm, "shared", None),
            "percent": vm.percent,
        },
        "swap": {
            "total": swap.total,
            "used": swap.used,
            "free": swap.free,
            "percent": swap.percent,
            "sin": swap.sin,
            "sout": swap.sout,
        },
    }


@APP.route("/api/memory", methods=["GET"])
def api_memory():
    """Memory + swap panel."""
    return jsonify(
        {
            "memory": memory_swap(),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def disk_io_counters_map():
    """Return per-device I/O counters keyed by device name, best effort."""
    try:
        raw = psutil.disk_io_counters(perdisk=True) or {}
    except Exception:  # pragma: no cover - defensive
        raw = {}
    out = {}
    for dev, c in raw.items():
        out[dev] = {
            "read_count": c.read_count,
            "write_count": c.write_count,
            "read_bytes": c.read_bytes,
            "write_bytes": c.write_bytes,
            "read_time": c.read_time,
            "write_time": c.write_time,
        }
    return out


def smartctl_device(dev):
    """Try to fetch SMART health/temperature for a device via smartctl.

    Returns None when smartctl is unavailable or the device yields no data.
    """
    import shutil
    import subprocess

    smartctl = shutil.which("smartctl")
    if not smartctl:
        return None
    try:
        res = subprocess.run(
            [smartctl, "-H", "-A", "/dev/" + dev],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode not in (0, 2, 4, 6, 8):  # smartctl exit codes
            return None
        health = None
        temperature = None
        for line in res.stdout.splitlines():
            low = line.lower()
            if "overall-health" in low or "health status" in low:
                parts = line.split(":", 1)
                if len(parts) == 2:
                    health = parts[1].strip()
            if "temperature" in low or "temp" in low:
                # naive numeric extraction
                import re as _re
                m = _re.search(r"(\d{1,3})\s*°?C", line)
                if m:
                    temperature = int(m.group(1))
        return {"health": health, "temperature_c": temperature}
    except Exception:  # pragma: no cover - defensive
        return None


@APP.route("/api/disk", methods=["GET"])
def api_disk():
    """Disk panel: grouped + per-disk usage + SMART (best effort)."""
    ignored_mounts = set(CONFIG.get("ignored", {}).get("mounts", []))
    ignored_fs = set(CONFIG.get("ignored", {}).get("filesystems", []))
    io = disk_io_counters_map()

    per_disk = []
    total_bytes = 0
    used_bytes = 0
    free_bytes = 0

    for part in psutil.disk_partitions(all=False):
        if part.mountpoint in ignored_mounts:
            continue
        if part.fstype in ignored_fs:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        total_bytes += usage.total
        used_bytes += usage.used
        free_bytes += usage.free

        device = part.device
        dev_name = device.replace("/dev/", "") if device.startswith("/dev/") else device
        smart = smartctl_device(dev_name)

        per_disk.append(
            {
                "device": device,
                "mountpoint": part.mountpoint,
                "fstype": part.fstype,
                "opts": part.opts,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": usage.percent,
                "io": io.get(dev_name),
                "smart": smart,
            }
        )

    grouped = {
        "total": total_bytes,
        "used": used_bytes,
        "free": free_bytes,
        "percent": round((used_bytes / total_bytes) * 100, 1) if total_bytes else 0.0,
        "count": len(per_disk),
    }

    return jsonify(
        {
            "grouped": grouped,
            "per_disk": per_disk,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def active_connections_count():
    """Count established TCP connections (best effort)."""
    try:
        conns = psutil.net_connections(kind="tcp")
        return sum(1 for c in conns if c.status == psutil.CONN_ESTABLISHED)
    except Exception:  # pragma: no cover - defensive
        return None


@APP.route("/api/network", methods=["GET"])
def api_network():
    """Network panel: per-interface metrics."""
    ignored_ifaces = set(CONFIG.get("ignored", {}).get("interfaces", []))
    io = psutil.net_io_counters(pernic=True) or {}
    addrs = psutil.net_if_addrs() or {}
    stats = psutil.net_if_stats() or {}

    per_interface = []
    for iface, counters in io.items():
        if iface in ignored_ifaces:
            continue
        iface_stats = stats.get(iface)
        iface_addrs = addrs.get(iface, [])
        ipv4 = []
        ipv6 = []
        mac = None
        for a in iface_addrs:
            fam = a.family
            if fam == getattr(psutil, "AF_INET", 2):
                ipv4.append(a.address)
            elif fam == getattr(psutil, "AF_INET6", 10):
                ipv6.append(a.address)
            elif fam in (getattr(psutil, "AF_LINK", 17), getattr(psutil, "AF_PACKET", 17)):
                mac = a.address

        per_interface.append(
            {
                "interface": iface,
                "bytes_sent": counters.bytes_sent,
                "bytes_recv": counters.bytes_recv,
                "packets_sent": counters.packets_sent,
                "packets_recv": counters.packets_recv,
                "errin": counters.errin,
                "errout": counters.errout,
                "dropin": counters.dropin,
                "dropout": counters.dropout,
                "isup": iface_stats.isup if iface_stats else None,
                "duplex": str(iface_stats.duplex) if iface_stats else None,
                "speed": iface_stats.speed if iface_stats else None,  # MB/s
                "mtu": iface_stats.mtu if iface_stats else None,
                "ipv4": ipv4,
                "ipv6": ipv6,
                "mac": mac,
            }
        )

    return jsonify(
        {
            "per_interface": per_interface,
            "active_connections": active_connections_count(),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def gpu_metrics_via_pynvml():
    """Return GPU metrics using pynvml, best effort."""
    try:
        import pynvml
    except ImportError:
        return {"available": False, "reason": "pynvml not installed"}

    try:
        pynvml.nvmlInit()
    except Exception as e:  # pragma: no cover - depends on hardware/driver
        return {"available": False, "reason": f"nvmlInit failed: {e}"}

    gpus = []
    try:
        count = pynvml.nvmlDeviceGetCount()
        for i in range(count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            try:
                name = pynvml.nvmlDeviceGetName(handle)
                if isinstance(name, bytes):
                    name = name.decode()
            except Exception:
                name = None
            try:
                util = pynvml.nvmlDeviceGetUtilizationRates(handle)
                gpu_util = util.gpu
                mem_util = util.memory
            except Exception:
                gpu_util = None
                mem_util = None
            try:
                mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                mem_total = mem.total
                mem_used = mem.used
                mem_free = mem.free
            except Exception:
                mem_total = mem_used = mem_free = None
            try:
                temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
            except Exception:
                temp = None
            try:
                power = pynvml.nvmlDeviceGetPowerUsage(handle)  # milliwatts
                power_w = round(power / 1000.0, 1) if power is not None else None
            except Exception:
                power_w = None
            try:
                fan = pynvml.nvmlDeviceGetFanSpeed(handle)
            except Exception:
                fan = None
            try:
                clocks = pynvml.nvmlDeviceGetClockInfo(handle, pynvml.NVML_CLOCK_GRAPHICS)
            except Exception:
                clocks = None

            gpus.append(
                {
                    "index": i,
                    "name": name,
                    "utilization_percent": gpu_util,
                    "memory_util_percent": mem_util,
                    "memory_total": mem_total,
                    "memory_used": mem_used,
                    "memory_free": mem_free,
                    "memory_percent": round((mem_used / mem_total) * 100, 1)
                    if mem_total and mem_used is not None
                    else None,
                    "temperature_c": temp,
                    "power_w": power_w,
                    "fan_percent": fan,
                    "clock_graphics_mhz": clocks,
                }
            )
    finally:
        try:
            pynvml.nvmlShutdown()
        except Exception:
            pass

    return {"available": True, "gpus": gpus}


def gpu_metrics_via_nvidia_smi():
    """Return GPU metrics by parsing nvidia-smi output, best effort."""
    import shutil
    import subprocess

    smi = shutil.which("nvidia-smi")
    if not smi:
        return {"available": False, "reason": "nvidia-smi not found"}

    query = (
        "index,name,utilization.gpu,memory.total,memory.used,memory.free,"
        "temperature.gpu,power.draw,fan.speed,clocks.current.graphics,"
        "clocks.current.memory"
    )
    try:
        res = subprocess.run(
            [smi, "--query-gpu=" + query, "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception as e:  # pragma: no cover - depends on hardware/driver
        return {"available": False, "reason": f"nvidia-smi failed: {e}"}

    if res.returncode != 0:
        return {"available": False, "reason": res.stderr.strip() or "nvidia-smi error"}

    gpus = []
    for line in res.stdout.strip().splitlines():
        if not line.strip():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 11:
            continue

        def to_float(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return None

        idx = to_float(parts[0])
        name = parts[1] if parts[1] not in ("[Not Supported]", "N/A", "") else None
        gpu_util = to_float(parts[2])
        mem_total = to_float(parts[3])  # MiB
        mem_used = to_float(parts[4])
        mem_free = to_float(parts[5])
        temp = to_float(parts[6])
        power = to_float(parts[7])  # W
        fan = to_float(parts[8])
        clock_gfx = to_float(parts[9])
        clock_mem = to_float(parts[10])

        gpus.append(
            {
                "index": int(idx) if idx is not None else None,
                "name": name,
                "utilization_percent": gpu_util,
                "memory_util_percent": None,
                "memory_total": int(mem_total * 1024 * 1024) if mem_total else None,
                "memory_used": int(mem_used * 1024 * 1024) if mem_used else None,
                "memory_free": int(mem_free * 1024 * 1024) if mem_free else None,
                "memory_percent": round((mem_used / mem_total) * 100, 1)
                if mem_total and mem_used is not None
                else None,
                "temperature_c": temp,
                "power_w": power,
                "fan_percent": fan,
                "clock_graphics_mhz": clock_gfx,
                "clock_memory_mhz": clock_mem,
            }
        )

    return {"available": True, "gpus": gpus}


def gpu_metrics_via_proc_nvidia():
    """Return GPU info from /proc/driver/nvidia/gpus/, best effort.

    Used when pynvml/nvidia-smi fail due to driver/library version mismatch.
    Provides static GPU info (model, UUID, bus location) without live metrics.
    """
    import os as _os
    import re as _re

    gpus_dir = "/proc/driver/nvidia/gpus"
    if not _os.path.isdir(gpus_dir):
        return {"available": False, "reason": "/proc/driver/nvidia/gpus not found", "gpus": []}

    gpus = []
    try:
        entries = sorted(_os.listdir(gpus_dir))
    except OSError:
        return {"available": False, "reason": "cannot list /proc/driver/nvidia/gpus", "gpus": []}

    for idx, entry in enumerate(entries):
        info_path = _os.path.join(gpus_dir, entry, "information")
        info = {}
        try:
            with open(info_path, "r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if ":" in line:
                        key, val = line.split(":", 1)
                        info[key.strip().lower().replace(" ", "_")] = val.strip()
        except OSError:
            continue

        name = info.get("model") or ""
        if not name:
            # Try lspci for the name by bus location
            bus = info.get("bus_location") or ""
            name = lspci_gpu_name_by_bus(bus) or "NVIDIA GPU"

        gpus.append(
            {
                "index": idx,
                "name": name,
                "utilization_percent": None,
                "memory_util_percent": None,
                "memory_total": None,
                "memory_used": None,
                "memory_free": None,
                "memory_percent": None,
                "temperature_c": None,
                "power_w": None,
                "fan_percent": None,
                "clock_graphics_mhz": None,
                "bus_location": info.get("bus_location") or "",
                "uuid": info.get("gpu_uuid") or "",
                "firmware": info.get("gpu_firmware") or "",
                "source": "/proc/driver/nvidia",
            }
        )

    return {"available": True, "gpus": gpus, "reason": "live metrics unavailable (driver/library mismatch)"}


def lspci_gpu_name_by_bus(bus):
    """Look up GPU name by PCI bus location via lspci, best effort."""
    import shutil
    import subprocess

    lspci = shutil.which("lspci")
    if not lspci or not bus:
        return None
    try:
        res = subprocess.run(
            [lspci, "-nn", "-s", bus],
            capture_output=True, text=True, timeout=5,
        )
        if res.returncode != 0:
            return None
        for line in res.stdout.splitlines():
            # Format: "01:00.0 VGA compatible controller [0300]: NVIDIA Corporation TU116M [GeForce GTX 1660 Ti Mobile] [10de:2191] (rev a1)"
            if "] " in line:
                name = line.split("] ", 1)[1]
                # Strip bracket codes like [10de:2191] (rev a1)
                name = _strip_brackets(name)
                return name.strip()
    except Exception:  # pragma: no cover - defensive
        pass
    return None


def _strip_brackets(s):
    import re as _re
    return _re.sub(r"\s*\[[^\]]*\]\s*", " ", s).strip()


def gpu_metrics_via_lspci():
    """Return GPU info from lspci, best effort (last resort)."""
    import shutil
    import subprocess

    lspci = shutil.which("lspci")
    if not lspci:
        return {"available": False, "reason": "lspci not found", "gpus": []}

    try:
        res = subprocess.run(
            [lspci, "-nn"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception:  # pragma: no cover - defensive
        return {"available": False, "reason": "lspci failed", "gpus": []}

    gpus = []
    idx = 0
    for line in res.stdout.splitlines():
        low = line.lower()
        if ("vga compatible controller" in low or "3d controller" in low) and ("nvidia" in low or "amd" in low or "radeon" in low or "intel" in low):
            name = _strip_brackets(line.split("] ", 1)[1] if "] " in line else line)
            gpus.append(
                {
                    "index": idx,
                    "name": name.strip(),
                    "utilization_percent": None,
                    "memory_util_percent": None,
                    "memory_total": None,
                    "memory_used": None,
                    "memory_free": None,
                    "memory_percent": None,
                    "temperature_c": None,
                    "power_w": None,
                    "fan_percent": None,
                    "clock_graphics_mhz": None,
                    "bus_location": "",
                    "uuid": "",
                    "firmware": "",
                    "source": "lspci",
                }
            )
            idx += 1

    return {"available": len(gpus) > 0, "gpus": gpus, "reason": None if gpus else "no GPU found via lspci"}


@APP.route("/api/gpu", methods=["GET"])
def api_gpu():
    """GPU panel: grouped + per-GPU metrics (via pynvml, nvidia-smi, /proc, lspci)."""
    result = gpu_metrics_via_pynvml()
    if not result.get("available"):
        result = gpu_metrics_via_nvidia_smi()
    if not result.get("available"):
        result = gpu_metrics_via_proc_nvidia()
    if not result.get("available"):
        result = gpu_metrics_via_lspci()

    gpus = result.get("gpus", []) if result.get("available") else []

    grouped = {
        "available": result.get("available", False),
        "reason": result.get("reason"),
        "count": len(gpus),
        "utilization_percent": None,
        "memory_total": 0,
        "memory_used": 0,
        "temperature_c": None,
        "power_w": None,
    }
    usable = [g for g in gpus if g.get("utilization_percent") is not None]
    if usable:
        grouped["utilization_percent"] = round(
            sum(g["utilization_percent"] for g in usable) / len(usable), 1
        )
    mem_totals = [g["memory_total"] for g in gpus if g.get("memory_total")]
    mem_useds = [g["memory_used"] for g in gpus if g.get("memory_used")]
    if mem_totals:
        grouped["memory_total"] = sum(mem_totals)
        grouped["memory_used"] = sum(mem_useds) if mem_useds else 0
        grouped["memory_percent"] = round((grouped["memory_used"] / grouped["memory_total"]) * 100, 1)
    temps = [g["temperature_c"] for g in gpus if g.get("temperature_c") is not None]
    if temps:
        grouped["temperature_c"] = max(temps)
    powers = [g["power_w"] for g in gpus if g.get("power_w") is not None]
    if powers:
        grouped["power_w"] = round(sum(powers), 1)

    return jsonify(
        {
            "grouped": grouped,
            "per_gpu": gpus,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def process_info(proc):
    """Extract a normalized process dict from a psutil Process, best effort."""
    try:
        with proc.oneshot():
            info = proc.info
            pid = info.get("pid")
            if pid is None:
                return None
            try:
                mem = proc.memory_info()
                mem_rss = mem.rss
                mem_vms = mem.vms
            except Exception:
                mem_rss = None
                mem_vms = None
            try:
                io = proc.io_counters()
                io_read_bytes = io.read_bytes
                io_write_bytes = io.write_bytes
            except Exception:
                io_read_bytes = None
                io_write_bytes = None
            try:
                fds = proc.num_fds()
            except Exception:
                fds = None
            try:
                create_time = proc.create_time()
                runtime = time.time() - create_time if create_time else None
            except Exception:
                runtime = None
            try:
                username = proc.username()
            except Exception:
                username = None
            try:
                nice = proc.nice()
            except Exception:
                nice = None
            return {
                "pid": pid,
                "name": info.get("name") or "",
                "username": username,
                "status": info.get("status") or "",
                "cpu_percent": info.get("cpu_percent") or 0.0,
                "memory_percent": info.get("memory_percent") or 0.0,
                "memory_rss": mem_rss,
                "memory_vms": mem_vms,
                "io_read_bytes": io_read_bytes,
                "io_write_bytes": io_write_bytes,
                "num_fds": fds,
                "nice": nice,
                "runtime_seconds": round(runtime, 1) if runtime is not None else None,
                "cmdline": " ".join(proc.cmdline()) or info.get("name") or "",
            }
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return None


@APP.route("/api/processes", methods=["GET"])
def api_processes():
    """Processes panel: process list + top hoggers by CPU/memory/disk I/O."""
    processes = []
    for proc in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_percent", "status"]):
        entry = process_info(proc)
        if entry:
            processes.append(entry)

    # Sort snapshots: top CPU first for hogger detection
    by_cpu = sorted(processes, key=lambda p: p["cpu_percent"], reverse=True)
    by_mem = sorted(processes, key=lambda p: p["memory_percent"], reverse=True)
    by_io = sorted(
        processes,
        key=lambda p: ((p["io_read_bytes"] or 0) + (p["io_write_bytes"] or 0)),
        reverse=True,
    )

    zombies = [p for p in processes if p["status"] == "zombie"]

    return jsonify(
        {
            "count": len(processes),
            "zombie_count": len(zombies),
            "zombies": zombies[:10],
            "top_cpu": by_cpu[:10],
            "top_memory": by_mem[:10],
            "top_io": by_io[:10],
            "all": processes,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def nvme_devices():
    """Discover NVMe devices via nvme list, best effort."""
    import shutil
    import subprocess

    nvme = shutil.which("nvme")
    if not nvme:
        return {"available": False, "reason": "nvme CLI not found", "devices": []}

    try:
        res = subprocess.run(
            [nvme, "list", "-o", "json"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception as e:  # pragma: no cover - depends on hardware
        return {"available": False, "reason": f"nvme list failed: {e}", "devices": []}

    if res.returncode != 0:
        return {"available": False, "reason": res.stderr.strip() or "nvme list error", "devices": []}

    try:
        data = json.loads(res.stdout)
    except (json.JSONDecodeError, ValueError):
        return {"available": False, "reason": "nvme list output not JSON", "devices": []}

    devices = data.get("Devices", []) if isinstance(data, dict) else []
    return {"available": True, "devices": devices}


def nvme_smart_log(dev_path):
    """Fetch SMART / health log for an NVMe device, best effort."""
    import shutil
    import subprocess

    nvme = shutil.which("nvme")
    if not nvme:
        return None

    try:
        res = subprocess.run(
            [nvme, "smart-log", dev_path, "-o", "json"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except Exception:  # pragma: no cover - depends on hardware
        return None

    if res.returncode != 0:
        return None

    try:
        return json.loads(res.stdout)
    except (json.JSONDecodeError, ValueError):
        return None


@APP.route("/api/nvram", methods=["GET"])
def api_nvram():
    """NVRAM panel: NVMe device health, temperature, spare capacity, errors, % used."""
    result = nvme_devices()
    devices = result.get("devices", []) if result.get("available") else []

    per_device = []
    for dev in devices:
        dev_path = dev.get("DevicePath") or dev.get("Device") or ""
        smart = nvme_smart_log(dev_path) if dev_path else None

        # Extract SMART fields, best effort
        temp = None
        spare_pct = None
        used_pct = None
        media_errors = None
        num_err_log_entries = None
        critical_warning = None
        power_on_hours = None
        unsafe_shutdowns = None

        if isinstance(smart, dict):
            # temperature in Kelvin typically
            temp_raw = smart.get("temperature")
            if temp_raw is not None:
                try:
                    temp = round(temp_raw / 1000.0, 1)  # millikelvin -> Celsius
                except (TypeError, ValueError):
                    temp = None
            spare_pct = smart.get("spare")
            used_pct = smart.get("percentage_used")
            media_errors = smart.get("media_errors")
            num_err_log_entries = smart.get("num_err_log_entries")
            critical_warning = smart.get("critical_warning")
            power_on_hours = smart.get("power_on_hours")
            unsafe_shutdowns = smart.get("unsafe_shutdowns")

        per_device.append(
            {
                "device_path": dev_path,
                "model": dev.get("Model") or dev.get("ModelNumber") or "",
                "serial": dev.get("Serial Number") or dev.get("Serial") or "",
                "firmware": dev.get("Firmware") or dev.get("FirmwareRevision") or "",
                "capacity": dev.get("Total Capacity") or dev.get("Capacity") or "",
                "temperature_c": temp,
                "spare_percent": spare_pct,
                "used_percent": used_pct,
                "media_errors": media_errors,
                "num_err_log_entries": num_err_log_entries,
                "critical_warning": critical_warning,
                "power_on_hours": power_on_hours,
                "unsafe_shutdowns": unsafe_shutdowns,
                "smart": smart,
            }
        )

    grouped = {
        "available": result.get("available", False),
        "reason": result.get("reason"),
        "count": len(per_device),
        "any_critical_warning": any(
            d["critical_warning"] not in (None, 0) for d in per_device
        ),
        "max_temperature_c": max((d["temperature_c"] or 0 for d in per_device), default=None),
    }

    return jsonify(
        {
            "grouped": grouped,
            "per_device": per_device,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


# ── Alerts engine ─────────────────────────────────────────────────────────────
ALERTS: list = []
ALERTS_LOCK = threading.Lock()
ALERT_ID_COUNTER = 0


def _next_alert_id():
    global ALERT_ID_COUNTER
    ALERT_ID_COUNTER += 1
    return ALERT_ID_COUNTER


def add_alert(source, severity, message, details=None):
    """Add an alert to the in-memory store. Returns the alert dict."""
    alert = {
        "id": _next_alert_id(),
        "source": source,
        "severity": severity,  # info | warning | critical
        "message": message,
        "details": details or {},
        "acknowledged": False,
        "created_at": datetime.now(tz=timezone.utc).isoformat(),
        "acknowledged_at": None,
    }
    with ALERTS_LOCK:
        ALERTS.insert(0, alert)
        # Cap the store to avoid unbounded growth
        if len(ALERTS) > 1000:
            del ALERTS[1000:]
    return alert


def acknowledge_alert(alert_id):
    """Mark an alert as acknowledged. Returns True if found."""
    with ALERTS_LOCK:
        for a in ALERTS:
            if a["id"] == alert_id:
                a["acknowledged"] = True
                a["acknowledged_at"] = datetime.now(tz=timezone.utc).isoformat()
                return True
    return False


def evaluate_health_alerts(health):
    """Evaluate the latest health snapshot and add alerts for threshold breaches."""
    thresholds = CONFIG.get("thresholds", {})
    crit_cpu = thresholds.get("cpu_percent_critical", 90)
    warn_cpu = thresholds.get("cpu_percent_warning", 75)
    crit_mem = thresholds.get("memory_percent_critical", 90)
    warn_mem = thresholds.get("memory_percent_warning", 75)
    crit_disk = thresholds.get("disk_percent_critical", 90)
    warn_disk = thresholds.get("disk_percent_warning", 75)
    crit_load = thresholds.get("load_per_cpu_critical", 4.0)
    warn_load = thresholds.get("load_per_cpu_warning", 2.0)
    crit_temp = thresholds.get("temperature_critical_c", 85)
    warn_temp = thresholds.get("temperature_warning_c", 70)

    cpu_pct = health.get("cpu_percent", 0)
    mem_pct = health.get("memory_percent", 0)
    disk_pct = health.get("disk_pressure_percent", 0)
    load1 = health.get("load_average", {}).get("1min", 0)
    load_per_cpu = health.get("load_per_cpu", 0)

    # CPU
    if cpu_pct >= crit_cpu:
        add_alert("cpu", "critical", f"CPU usage critical: {cpu_pct}%",
                  {"cpu_percent": cpu_pct, "threshold": crit_cpu})
    elif cpu_pct >= warn_cpu:
        add_alert("cpu", "warning", f"CPU usage high: {cpu_pct}%",
                  {"cpu_percent": cpu_pct, "threshold": warn_cpu})

    # Memory
    if mem_pct >= crit_mem:
        add_alert("memory", "critical", f"Memory usage critical: {mem_pct}%",
                  {"memory_percent": mem_pct, "threshold": crit_mem})
    elif mem_pct >= warn_mem:
        add_alert("memory", "warning", f"Memory usage high: {mem_pct}%",
                  {"memory_percent": mem_pct, "threshold": warn_mem})

    # Disk
    if disk_pct >= crit_disk:
        add_alert("disk", "critical", f"Disk usage critical: {disk_pct}%",
                  {"disk_percent": disk_pct, "threshold": crit_disk})
    elif disk_pct >= warn_disk:
        add_alert("disk", "warning", f"Disk usage high: {disk_pct}%",
                  {"disk_percent": disk_pct, "threshold": warn_disk})

    # Load
    if load_per_cpu >= crit_load:
        add_alert("load", "critical", f"Load average critical: {load1:.2f} (per CPU: {load_per_cpu:.2f})",
                  {"load_1min": load1, "load_per_cpu": load_per_cpu, "threshold": crit_load})
    elif load_per_cpu >= warn_load:
        add_alert("load", "warning", f"Load average high: {load1:.2f} (per CPU: {load_per_cpu:.2f})",
                  {"load_1min": load1, "load_per_cpu": load_per_cpu, "threshold": warn_load})

    # Temperature (from CPU panel temperatures)
    temps = health.get("temperatures") or []
    for t in temps:
        cur = t.get("current")
        if cur is None:
            continue
        if cur >= crit_temp:
            add_alert("temperature", "critical",
                      f"Temperature critical: {t.get('label','sensor')} at {cur}°C",
                      {"label": t.get("label"), "temperature_c": cur, "threshold": crit_temp})
        elif cur >= warn_temp:
            add_alert("temperature", "warning",
                      f"Temperature high: {t.get('label','sensor')} at {cur}°C",
                      {"label": t.get("label"), "temperature_c": cur, "threshold": warn_temp})


@APP.route("/api/alerts", methods=["GET"])
def api_alerts():
    """List alerts. Query params: acknowledged (true/false/all), severity, limit."""
    with ALERTS_LOCK:
        alerts = list(ALERTS)

    acknowledged = request.args.get("acknowledged", "all")
    severity = request.args.get("severity", "all")
    try:
        limit = int(request.args.get("limit", "50"))
    except ValueError:
        limit = 50

    filtered = []
    for a in alerts:
        if acknowledged != "all":
            want_ack = acknowledged.lower() == "true"
            if a["acknowledged"] != want_ack:
                continue
        if severity != "all" and a["severity"] != severity:
            continue
        filtered.append(a)

    return jsonify(
        {
            "count": len(filtered),
            "unacknowledged_count": sum(1 for a in alerts if not a["acknowledged"]),
            "alerts": filtered[:limit],
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/alerts/acknowledge", methods=["POST"])
def api_acknowledge_alert():
    """Acknowledge a single alert. Body: {'id': <alert_id>}."""
    data = request.get_json(silent=True) or {}
    alert_id = data.get("id")
    if alert_id is None:
        return jsonify({"error": "alert id is required"}), 400
    ok = acknowledge_alert(int(alert_id))
    if not ok:
        return jsonify({"error": "alert not found"}), 404
    return jsonify({"acknowledged": True, "id": alert_id})


@APP.route("/api/alerts/acknowledge-all", methods=["POST"])
def api_acknowledge_all():
    """Acknowledge all unacknowledged alerts."""
    with ALERTS_LOCK:
        count = 0
        now = datetime.now(tz=timezone.utc).isoformat()
        for a in ALERTS:
            if not a["acknowledged"]:
                a["acknowledged"] = True
                a["acknowledged_at"] = now
                count += 1
    return jsonify({"acknowledged_count": count})


def read_file_lines(path, max_lines=5000):
    """Read the last max_lines of a text file, best effort."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except (OSError, FileNotFoundError):
        return []
    return lines[-max_lines:]


def parse_auth_log():
    """Parse auth logs for suspected accesses. Returns list of events."""
    import re as _re

    auth_paths = ["/var/log/auth.log", "/var/log/secure"]
    events = []
    seen = set()

    for path in auth_paths:
        if not os.path.exists(path):
            continue
        lines = read_file_lines(path)
        for line in lines:
            low = line.lower()
            # Failed password / failed login
            if "failed password" in low or "authentication failure" in low:
                m = _re.search(r"for (\S+) from ([\d.:a-fA-F]+)", line)
                user = m.group(1) if m else "unknown"
                src = m.group(2) if m else "unknown"
                key = ("failed_login", user, src, line[:80])
                if key in seen:
                    continue
                seen.add(key)
                events.append(
                    {
                        "type": "failed_login",
                        "severity": "warning",
                        "user": user,
                        "source": src,
                        "raw": line.strip(),
                        "timestamp": _extract_syslog_timestamp(line),
                    }
                )
            # Accepted password / successful login
            elif "accepted password" in low or "accepted publickey" in low:
                m = _re.search(r"for (\S+) from ([\d.:a-fA-F]+)", line)
                user = m.group(1) if m else "unknown"
                src = m.group(2) if m else "unknown"
                key = ("accepted_login", user, src, line[:80])
                if key in seen:
                    continue
                seen.add(key)
                events.append(
                    {
                        "type": "accepted_login",
                        "severity": "info",
                        "user": user,
                        "source": src,
                        "raw": line.strip(),
                        "timestamp": _extract_syslog_timestamp(line),
                    }
                )
            # Root login attempt
            if "root" in low and ("session opened" in low or "login" in low):
                key = ("root_login", line[:80])
                if key in seen:
                    continue
                seen.add(key)
                events.append(
                    {
                        "type": "root_login",
                        "severity": "warning",
                        "user": "root",
                        "source": "auth.log",
                        "raw": line.strip(),
                        "timestamp": _extract_syslog_timestamp(line),
                    }
                )
            # sudo usage
            if "sudo:" in low and ("session opened" in low or "command" in low):
                m = _re.search(r"USER=(\S+)", line)
                user = m.group(1) if m else "unknown"
                key = ("sudo", user, line[:80])
                if key in seen:
                    continue
                seen.add(key)
                events.append(
                    {
                        "type": "sudo",
                        "severity": "info",
                        "user": user,
                        "source": "auth.log",
                        "raw": line.strip(),
                        "timestamp": _extract_syslog_timestamp(line),
                    }
                )
        break  # use the first available auth log

    return events


def _extract_syslog_timestamp(line):
    """Best-effort extraction of a syslog-style timestamp from a log line."""
    import re as _re
    m = _re.match(r"^(\w{3}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})", line)
    return m.group(1) if m else None


def recent_users():
    """List users from /etc/passwd with UID >= 1000 (regular users)."""
    users = []
    try:
        import pwd

        for entry in pwd.getpwall():
            if entry.pw_uid >= 1000:
                users.append(
                    {
                        "name": entry.pw_name,
                        "uid": entry.pw_uid,
                        "shell": entry.pw_shell,
                        "home": entry.pw_dir,
                    }
                )
    except Exception:  # pragma: no cover - defensive
        pass
    return users


@APP.route("/api/security", methods=["GET"])
def api_security():
    """Security / suspected-access panel."""
    auth_events = parse_auth_log()

    # Sort most recent first
    auth_events.sort(key=lambda e: e.get("timestamp") or "", reverse=True)

    return jsonify(
        {
            "auth_events": auth_events[:100],
            "auth_event_count": len(auth_events),
            "recent_users": recent_users(),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def read_file_lines(path, max_lines=5000):
    """Read the last max_lines of a text file, best effort."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except (OSError, FileNotFoundError):
        return []
    return lines[-max_lines:]


def parse_kernel_log_errors():
    """Parse kernel logs (dmesg/kern.log/syslog) for disk & memory errors.

    Returns a list of error events: {type, severity, message, raw, timestamp}.
    Types: disk_io_error, fs_readonly_remount, oom_killer, memory_ecc, memory_ce.
    """
    import re as _re

    log_paths = ["/var/log/kern.log", "/var/log/syslog", "/var/log/dmesg"]
    events = []
    seen = set()

    disk_io_re = _re.compile(
        r"(I/O error|buffer I/O error|dev .* sector|failed command|"
        r"ata.*error|media error|unrecovered read error)",
        _re.IGNORECASE,
    )
    fs_ro_re = _re.compile(
        r"(remounting filesystem read-only|Errors=remount-ro|"
        r"Aborting journal|detected IO error|filesystem errors)",
        _re.IGNORECASE,
    )
    oom_re = _re.compile(
        r"(Out of memory|Kill process|oom-killer|oom_reaper|invoked oom-killer)",
        _re.IGNORECASE,
    )
    mem_err_re = _re.compile(
        r"(Machine Check Exception|MCE|hardware memory error|EDAC|"
        r"corrected error|uncorrected error|DRAM error|memory failure)",
        _re.IGNORECASE,
    )

    for path in log_paths:
        if not os.path.exists(path):
            continue
        lines = read_file_lines(path)
        for line in lines:
            low = line.lower()
            matched = None
            if disk_io_re.search(low):
                matched = ("disk_io_error", "critical", "Disk I/O error detected")
            elif fs_ro_re.search(low):
                matched = ("fs_readonly_remount", "critical",
                           "Filesystem remounted read-only (likely disk error)")
            elif oom_re.search(low):
                matched = ("oom_killer", "warning", "OOM killer invoked")
            elif mem_err_re.search(low):
                sev = "warning" if any(k in low for k in ("corrected", "ce ")) else "critical"
                matched = ("memory_ecc", sev, "Memory hardware error detected")
            if not matched:
                continue
            etype, sev, msg = matched
            key = (etype, line[:100])
            if key in seen:
                continue
            seen.add(key)
            events.append(
                {
                    "type": etype,
                    "severity": sev,
                    "message": msg,
                    "source": path,
                    "raw": line.strip(),
                    "timestamp": _extract_syslog_timestamp(line),
                }
        )
        # Only use the first existing kernel log to avoid duplicates
        break

    return events


@APP.route("/api/errors", methods=["GET"])
def api_errors():
    """Disk/memory error detection endpoint."""
    error_events = parse_kernel_log_errors()
    error_events.sort(key=lambda e: e.get("timestamp") or "", reverse=True)

    # Also raise alerts for newly detected errors
    for ev in error_events:
        add_alert(
            source=ev["type"],
            severity=ev["severity"],
            message=ev["message"],
            details={"raw": ev["raw"], "source": ev["source"], "timestamp": ev["timestamp"]},
        )

    return jsonify(
        {
            "count": len(error_events),
            "events": error_events[:100],
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def read_file_lines(path, max_lines=5000):
    """Read the last max_lines of a text file, best effort."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except (OSError, FileNotFoundError):
        return []
    return lines[-max_lines:]


@APP.route("/api/sensors", methods=["GET"])
def api_sensors():
    """Temperature / hardware sensors panel (hwmon via psutil)."""
    try:
        sensors = psutil.sensors_temperatures() or {}
    except Exception:  # pragma: no cover - defensive
        sensors = {}
    per_sensor = []
    for label, entries in sensors.items():
        for entry in entries:
            per_sensor.append(
                {
                    "adapter": label,
                    "name": entry.label or "",
                    "current": round(entry.current, 1)
                    if entry.current is not None
                    else None,
                    "high": round(entry.high, 1)
                    if entry.high is not None
                    else None,
                    "critical": round(entry.critical, 1)
                    if entry.critical is not None
                    else None,
                }
            )
    return jsonify(
        {
            "per_sensor": per_sensor,
            "count": len(per_sensor),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/battery", methods=["GET"])
def api_battery():
    """Battery / power status panel (laptop/UPS), best effort."""
    try:
        batt = psutil.sensors_battery()
    except Exception:  # pragma: no cover - defensive
        batt = None
    if not batt:
        return jsonify(
            {
                "available": False,
                "reason": "no battery/power device found",
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            }
        )
    return jsonify(
        {
            "available": True,
            "percent": round(batt.percent, 1),
            "power_plugged": batt.power_plugged,
            "secs_left": batt.secsleft
            if batt.secsleft is not None and batt.secsleft != psutil.POWER_TIME_UNKNOWN
            else None,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def run_cmd(cmd, timeout=8):
    """Run a shell command, return (returncode, stdout, stderr), best effort."""
    import shlex
    import subprocess

    try:
        res = subprocess.run(
            shlex.split(cmd),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return res.returncode, res.stdout, res.stderr
    except Exception as e:  # pragma: no cover - defensive
        return -1, "", str(e)


@APP.route("/api/services", methods=["GET"])
def api_services():
    """Systemd services panel: failed services + top resource consumers."""
    rc, out, err = run_cmd("systemctl list-units --type=service --state=failed --no-pager --no-legend")
    failed = []
    if rc == 0:
        for line in out.splitlines():
            parts = line.split(None, 4)
            if len(parts) >= 4:
                failed.append(
                    {
                        "unit": parts[0],
                        "load": parts[1],
                        "active": parts[2],
                        "sub": parts[3],
                        "description": parts[4] if len(parts) > 4 else "",
                    }
                )

    return jsonify(
        {
            "failed_count": len(failed),
            "failed": failed,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/docker", methods=["GET"])
def api_docker():
    """Docker containers panel, best effort."""
    import shlex
    import shutil
    import subprocess

    docker = shutil.which("docker")
    if not docker:
        return jsonify(
            {
                "available": False,
                "reason": "docker CLI not found",
                "containers": [],
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
            }
        )
    rc, out, err = run_cmd("docker ps --format '{{.Names}}|{{.Status}}|{{.Image}}|{{.Ports}}|{{.State}}'")
    containers = []
    if rc == 0:
        for line in out.splitlines():
            parts = line.split("|")
            if len(parts) >= 5:
                containers.append(
                    {
                        "name": parts[0],
                        "status": parts[1],
                        "image": parts[2],
                        "ports": parts[3],
                        "state": parts[4],
                    }
                )
    return jsonify(
        {
            "available": True,
            "count": len(containers),
            "containers": containers,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/logs", methods=["GET"])
def api_logs():
    """Log tailing panel. Query: path (log file), lines (default 50)."""
    import shlex
    import subprocess

    log_path = request.args.get("path", "/var/log/syslog")
    try:
        nlines = int(request.args.get("lines", "50"))
    except ValueError:
        nlines = 50
    nlines = max(1, min(nlines, 500))

    # Default candidate logs if path not provided / not readable
    candidates = [log_path] if log_path else []
    candidates += ["/var/log/syslog", "/var/log/auth.log", "/var/log/kern.log"]

    content = []
    used_path = None
    for p in candidates:
        if os.path.exists(p):
            used_path = p
            lines = read_file_lines(p, max_lines=nlines)
            content = [l.rstrip("\n") for l in lines]
            break

    return jsonify(
        {
            "path": used_path,
            "requested_path": log_path,
            "lines": content,
            "count": len(content),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def utmp_sessions():
    """List active user sessions from /var/run/utmp (who/w equivalent), best effort."""
    sessions = []
    try:
        import struct

        utmp_path = "/var/run/utmp"
        if not os.path.exists(utmp_path):
            return sessions
        # Linux utmp struct (32/64 bit compatible layout) — read fixed records.
        # utmp record: short type; pid; line[32]; id[4]; user[32]; host[256]; ...
        # We use a pragmatic parse; if struct is unavailable skip.
        try:
            with open(utmp_path, "rb") as fh:
                data = fh.read()
        except OSError:
            return sessions

        # Record size guess: try common Linux glibc utmp size (256+ bytes)
        rec_size = 256
        for off in range(0, len(data) - rec_size, rec_size):
            rec = data[off : off + rec_size]
            try:
                user = rec[0:32].split(b"\x00")[0].decode("utf-8", errors="replace").strip()
                line = rec[32:64].split(b"\x00")[0].decode("utf-8", errors="replace").strip()
                host = rec[164:420].split(b"\x00")[0].decode("utf-8", errors="replace").strip()
            except Exception:
                continue
            if user and all(32 <= ord(ch) <= 126 for ch in user):
                sessions.append({"user": user, "line": line, "host": host})
    except Exception:  # pragma: no cover - defensive
        pass
    return sessions


@APP.route("/api/sessions", methods=["GET"])
def api_sessions():
    """Active user sessions panel (utmp/who equivalent)."""
    return jsonify(
        {
            "sessions": utmp_sessions()[:100],
            "count": len(utmp_sessions()),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/ports", methods=["GET"])
def api_ports():
    """Listening ports + established connections panel."""
    listeners = []
    established = []
    try:
        conns = psutil.net_connections(kind="inet")
        for c in conns:
            entry = {
                "local": f"{c.laddr.ip}:{c.laddr.port}" if c.laddr else "",
                "remote": f"{c.raddr.ip}:{c.raddr.port}" if c.raddr else "",
                "status": c.status,
                "pid": c.pid,
            }
            if c.status == psutil.CONN_LISTEN:
                listeners.append(entry)
            elif c.status == psutil.CONN_ESTABLISHED:
                established.append(entry)
    except Exception:  # pragma: no cover - defensive
        pass
    return jsonify(
        {
            "listeners": listeners[:200],
            "listener_count": len(listeners),
            "established": established[:200],
            "established_count": len(established),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/updates", methods=["GET"])
def api_updates():
    """Pending package/security updates panel, best effort."""
    # apt (Debian/Ubuntu)
    rc, out, err = run_cmd("apt-get -s upgrade 2>/dev/null | grep '^Inst' | wc -l")
    apt_count = 0
    if rc == 0:
        try:
            apt_count = int(out.strip())
        except ValueError:
            apt_count = 0

    # security updates via unattended-upgrades / apt
    rc2, out2, err2 = run_cmd(
        "apt-get -s dist-upgrade 2>/dev/null | grep -i security | grep '^Inst' | wc -l"
    )
    sec_count = 0
    if rc2 == 0:
        try:
            sec_count = int(out2.strip())
        except ValueError:
            sec_count = 0

    return jsonify(
        {
            "package_manager": "apt",
            "pending_updates": apt_count,
            "security_updates": sec_count,
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/ntp", methods=["GET"])
def api_ntp():
    """NTP / time sync status panel, best effort."""
    rc, out, err = run_cmd("timedatectl status --no-pager 2>/dev/null")
    ntp_enabled = False
    ntp_synced = False
    if rc == 0:
        for line in out.splitlines():
            low = line.lower()
            if "system clock synchronized:" in low:
                ntp_synced = "yes" in low
            if "ntp service:" in low or "ntp enabled:" in low:
                ntp_enabled = "yes" in low

    return jsonify(
        {
            "ntp_enabled": ntp_enabled,
            "ntp_synced": ntp_synced,
            "source": "timedatectl",
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


@APP.route("/api/cron", methods=["GET"])
def api_cron():
    """Cron / at jobs panel, best effort."""
    jobs = []
    import shlex
    import subprocess

    # List crontabs for root and common system crons
    for path in ["/etc/crontab", "/var/spool/cron/crontabs/root"]:
        if os.path.exists(path):
            lines = read_file_lines(path)
            for line in lines:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    jobs.append({"source": path, "entry": stripped[:200]})
    # atq
    rc, out, err = run_cmd("atq 2>/dev/null")
    if rc == 0:
        for line in out.splitlines():
            jobs.append({"source": "atq", "entry": line.strip()[:200]})
    return jsonify(
        {
            "jobs": jobs[:100],
            "count": len(jobs),
            "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        }
    )


def main():
    server_cfg = CONFIG.get("server", {})
    host = server_cfg.get("host", "127.0.0.1")
    port = int(server_cfg.get("port", 5000))
    debug = bool(server_cfg.get("debug", False))
    APP.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    main()
