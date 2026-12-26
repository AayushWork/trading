#!/usr/bin/env python3
"""
Dashboard launcher with port cleanup.
Frees ports 8500 (dashboard) and 5000 (Kite callback) of this project's own stale processes
before launch and on exit. Unrelated processes on those ports are never killed.
"""

import sys
import subprocess
from pathlib import Path

from src.utils.port_cleaner import cleanup_ports, register_exit_cleanup

WORKSPACE_DIR = Path(__file__).resolve().parent


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8500

    print("🧹 Cleaning up stale dashboard processes on ports 8500 and 5000...")
    freed = cleanup_ports()
    if freed:
        print(f"✅ Freed occupied port(s): {freed}")
    else:
        print("✅ Ports are clean and ready.")

    register_exit_cleanup()

    print(f"🚀 Launching Zerodha Algo Trading Lab & Execution Dashboard on http://localhost:{port}...")
    streamlit_bin = WORKSPACE_DIR / ".venv/bin/streamlit"
    cmd = [
        str(streamlit_bin if streamlit_bin.exists() else "streamlit"),
        "run",
        "app.py",
        "--server.port",
        str(port),
        "--server.headless",
        "false",
    ]

    try:
        proc = subprocess.run(cmd, cwd=WORKSPACE_DIR)
        sys.exit(proc.returncode)
    except KeyboardInterrupt:
        print("\n🛑 Shutting down dashboard and cleaning up ports...")
        cleanup_ports()
        sys.exit(0)


if __name__ == "__main__":
    main()
