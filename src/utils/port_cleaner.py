import os
import signal
import sys
import atexit
import socket
import subprocess
from typing import List, Optional

from src.utils.logger import get_logger

logger = get_logger("utils.port_cleaner")

DEFAULT_PORTS = list(range(8500, 8526)) + [5000]


def is_port_in_use(port: int) -> bool:
    """Checks if a TCP port is currently occupied."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def kill_process_on_port(port: int, current_pid: Optional[int] = None) -> bool:
    """Finds and forcefully terminates any process listening on the specified port."""
    import time
    current_pid = current_pid or os.getpid()
    killed = False
    try:
        # Check specifically for processes listening on the port
        cmd = f"lsof -ti :{port} -sTCP:LISTEN"
        pids_str = subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
        if not pids_str:
            cmd = f"lsof -ti tcp:{port}"
            pids_str = subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()

        if pids_str:
            pids = [int(p) for p in pids_str.split() if p.isdigit()]
            for pid in pids:
                if pid != current_pid:
                    try:
                        os.kill(pid, signal.SIGKILL)
                        logger.info(f"Terminated stale process PID {pid} on port {port}.")
                        killed = True
                    except (ProcessLookupError, PermissionError):
                        pass
        if killed:
            time.sleep(0.15)
    except subprocess.CalledProcessError:
        pass
    except Exception as e:
        logger.debug(f"Error checking port {port}: {e}")
    return killed


def cleanup_ports(ports: Optional[List[int]] = None, current_pid: Optional[int] = None) -> List[int]:
    """Scans and forcefully frees all listed ports (default: 8500-8510, 5000)."""
    ports = ports or DEFAULT_PORTS
    current_pid = current_pid or os.getpid()
    freed = []
    for port in ports:
        if kill_process_on_port(port, current_pid):
            freed.append(port)
    return freed


def register_exit_cleanup(ports: Optional[List[int]] = None):
    """
    Registers atexit and signal handlers so that when the app/session shuts down,
    all occupied ports are automatically released.
    """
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
