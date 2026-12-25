"""
Automatic Port Pre-cleaner for Streamlit & Local Development Servers.
Ensures ports (8500 and 5000) are automatically cleared of stale processes
BEFORE Streamlit attempts to bind to port 8500.
"""

import os
import sys

# Detect if the current execution is launching streamlit
_is_streamlit = any("streamlit" in str(arg).lower() for arg in sys.argv)
_is_run = any(arg in sys.argv for arg in ["run", "app.py", "start_dashboard.py"])

if _is_streamlit or _is_run:
    try:
        from src.utils.port_cleaner import cleanup_ports
        # Clean port 8500 and 5000 before the server binds
        cleanup_ports(ports=[8500, 5000], current_pid=os.getpid())
    except Exception:
        pass
