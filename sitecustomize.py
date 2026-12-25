"""
Automatic Port Pre-cleaner for Streamlit & Local Development Servers.
Ensures port 8500 and 5000 are automatically cleared of stale processes
BEFORE Streamlit attempts to bind to port 8500.
"""

import os
import sys
import subprocess
import signal
import time

def _pre_clean():
    # Only run when streamlit is executing
    args_str = " ".join(sys.argv).lower()
    if "streamlit" in args_str and ("run" in args_str or "app.py" in args_str):
        current_pid = os.getpid()
        for port in [8500, 5000]:
            try:
                cmd = f"lsof -ti :{port} -sTCP:LISTEN"
                pids_str = subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
                if not pids_str:
                    cmd = f"lsof -ti tcp:{port}"
                    pids_str = subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL).strip()
                if pids_str:
                    pids = [int(p) for p in pids_str.split() if p.isdigit()]
                    killed = False
                    for pid in pids:
                        if pid != current_pid:
                            try:
                                os.kill(pid, signal.SIGKILL)
                                killed = True
                            except (ProcessLookupError, PermissionError):
                                pass
                    if killed:
                        time.sleep(0.2)
            except Exception:
                pass

_pre_clean()
