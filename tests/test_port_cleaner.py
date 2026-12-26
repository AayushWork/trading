import socket
import pytest
from src.utils.port_cleaner import is_port_in_use, cleanup_ports


def test_port_cleaner_detects_free_port():
    # An arbitrarily high port that is free
    free_port = 58921
    assert is_port_in_use(free_port) is False


def test_port_cleaner_detects_and_frees_bound_port():
    test_port = 58922
    # Bind a temporary socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", test_port))
    sock.listen(1)

    assert is_port_in_use(test_port) is True

    sock.close()
    assert is_port_in_use(test_port) is False


def test_sitecustomize_imports_cleanly():
    import sitecustomize
    assert sitecustomize is not None


def test_default_ports_are_dashboard_and_callback():
    from src.utils import port_cleaner

    assert port_cleaner.DASHBOARD_PORT == 8500
    assert port_cleaner.CALLBACK_PORT == 5000
    assert port_cleaner.DEFAULT_PORTS == [8500, 5000]


def test_unrelated_process_on_port_is_never_killed(monkeypatch):
    from src.utils import port_cleaner

    killed = []
    monkeypatch.setattr(port_cleaner, "_listening_pids", lambda port: [4242])
    monkeypatch.setattr(port_cleaner, "_process_command", lambda pid: "/usr/bin/some-database --port 8500")
    monkeypatch.setattr(port_cleaner.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    assert port_cleaner.cleanup_ports([8500], current_pid=1) == []
    assert killed == []


def test_streamlit_process_on_port_is_terminated(monkeypatch):
    import signal
    from src.utils import port_cleaner

    sent = []

    def fake_kill(pid, sig):
        sent.append((pid, sig))
        if sig == 0:
            raise ProcessLookupError  # process is gone after SIGTERM

    monkeypatch.setattr(port_cleaner, "_listening_pids", lambda port: [4242])
    monkeypatch.setattr(port_cleaner, "_process_command", lambda pid: "python -m streamlit run app.py")
    monkeypatch.setattr(port_cleaner.os, "kill", fake_kill)
    monkeypatch.setattr(port_cleaner.time, "sleep", lambda s: None)
    assert port_cleaner.cleanup_ports([8500], current_pid=1) == [8500]
    assert sent[0] == (4242, signal.SIGTERM)
    assert (4242, signal.SIGKILL) not in sent


def test_own_pid_is_never_killed(monkeypatch):
    from src.utils import port_cleaner

    killed = []
    monkeypatch.setattr(port_cleaner, "_listening_pids", lambda port: [77])
    monkeypatch.setattr(port_cleaner, "_process_command", lambda pid: "python -m streamlit run app.py")
    monkeypatch.setattr(port_cleaner.os, "kill", lambda pid, sig: killed.append(pid))
    assert port_cleaner.cleanup_ports([8500], current_pid=77) == []
    assert killed == []


def test_register_exit_cleanup_is_idempotent(monkeypatch):
    from src.utils import port_cleaner

    registered = []
    monkeypatch.setattr(port_cleaner, "_exit_cleanup_registered", False)
    monkeypatch.setattr(port_cleaner.atexit, "register", lambda fn: registered.append(fn))
    monkeypatch.setattr(port_cleaner.signal, "signal", lambda *a, **k: None)
    port_cleaner.register_exit_cleanup()
    port_cleaner.register_exit_cleanup()
    assert len(registered) == 1
