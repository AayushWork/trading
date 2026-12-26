import os
import signal
import sys
import atexit
import socket
import subprocess
import time
from pathlib import Path
from typing import List, Optional

from src.utils.logger import get_logger

logger = get_logger("utils.port_cleaner")

DASHBOARD_PORT = 8500
CALLBACK_PORT = 5000  # Kite redirect receiver (127.0.0.1:5000/callback)
DEFAULT_PORTS = [DASHBOARD_PORT, CALLBACK_PORT]

WORKSPACE_DIR = str(Path(__file__).resolve().parent.parent.parent)
# A process on one of our ports is only killed if its command line looks like ours.
OWNED_MARKERS = ("streamlit", "start_dashboard", WORKSPACE_DIR)

_exit_cleanup_registered = False


def is_port_in_use(port: int) -> bool:
    """Checks if a TCP port is currently occupied."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _process_command(pid: int) -> str:
    try:
        return subprocess.check_output(["ps", "-p", str(pid), "-o", "command="], text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return ""


def is_owned_process(pid: int) -> bool:
    """True if the process command line belongs to this project / Streamlit."""
    command = _process_command(pid).lower()
    return any(marker.lower() in command for marker in OWNED_MARKERS)


def _listening_pids(port: int) -> List[int]:
    try:
        out = subprocess.check_output(
            ["lsof", "-ti", f"tcp:{port}", "-sTCP:LISTEN"], text=True, stderr=subprocess.DEVNULL
        ).strip()
    except Exception:
        return []
    return [int(p) for p in out.split() if p.isdigit()]


def kill_process_on_port(port: int, current_pid: Optional[int] = None) -> bool:
    """Terminates this project's own (Streamlit/dashboard) listener on `port`. Unrelated processes are left alone."""
    current_pid = current_pid or os.getpid()
    killed = False
    for pid in _listening_pids(port):
        if pid == current_pid:
            continue
        if not is_owned_process(pid):
            logger.warning(f"Port {port} is held by an unrelated process (PID {pid}); leaving it running.")
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            for _ in range(10):
                time.sleep(0.1)
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
            else:
                os.kill(pid, signal.SIGKILL)
            logger.info(f"Terminated stale process PID {pid} on port {port}.")
            killed = True
        except (ProcessLookupError, PermissionError):
            pass
    return killed


def cleanup_ports(ports: Optional[List[int]] = None, current_pid: Optional[int] = None) -> List[int]:
    """Frees the listed ports (default: dashboard 8500 and callback 5000) of this project's own stale processes."""
    ports = ports or DEFAULT_PORTS
    current_pid = current_pid or os.getpid()
    return [port for port in ports if kill_process_on_port(port, current_pid)]


def register_exit_cleanup(ports: Optional[List[int]] = None):
    """Registers (once per process) an atexit handler that frees the project's ports on shutdown."""
    global _exit_cleanup_registered
    if _exit_cleanup_registered:
        return
    _exit_cleanup_registered = True

    ports_to_clean = ports or DEFAULT_PORTS
    my_pid = os.getpid()

    def _cleanup_handler(*args):
        logger.info("Session shutdown detected. Releasing occupied ports...")
        cleanup_ports(ports_to_clean, current_pid=my_pid)

    atexit.register(_cleanup_handler)

    # Register for SIGINT (Ctrl+C) and SIGTERM
    try:
        signal.signal(signal.SIGINT, lambda s, f: sys.exit(0))
        signal.signal(signal.SIGTERM, lambda s, f: sys.exit(0))
    except (ValueError, AttributeError):
        pass  # Handlers cannot be set if not in main thread
