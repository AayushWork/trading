"""
Pre-start cleanup for the dashboard: when `streamlit run` is launched from this workspace,
free port 8500 of this project's own stale Streamlit process (unrelated processes are never killed).
"""

import os
import sys


def _pre_clean():
    args_str = " ".join(sys.argv).lower()
    if "streamlit" in args_str and ("run" in args_str or "app.py" in args_str):
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            if here not in sys.path:
                sys.path.insert(0, here)
            from src.utils.port_cleaner import cleanup_ports, DASHBOARD_PORT

            cleanup_ports([DASHBOARD_PORT])
        except Exception:
            pass


_pre_clean()
